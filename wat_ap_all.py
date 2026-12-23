import time
import re
import os
import json
import sqlite3
import secrets
import hashlib
import shutil
import subprocess
from functools import wraps
from pathlib import Path
from datetime import datetime, timedelta
from flask import (
    Flask, request, redirect, url_for, session, render_template_string,
    flash, send_from_directory, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

# ============================================================
# พระสงฆ์สมไอซ์ — ระบบกฎหมายคณะสงฆ์และงานบริหาร
# Single-file Flask + SQLite
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "somice_sangha.db"
BACKUP_DIR = DATA_DIR / "backups"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
BACKUP_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-in-production")
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024

ADMIN_USER = os.environ.get("ADMIN_USER", "1482")
ADMIN_PASS = os.environ.get("ADMIN_PASS", "1842111482")

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "gif"}

# ------------------------- Database -------------------------

def restore_latest_backup_if_needed():
    """Restore the newest local DB backup only when the active DB is missing/empty."""
    if DB_PATH.exists() and DB_PATH.stat().st_size > 0:
        return False
    backups = sorted(BACKUP_DIR.glob("somice_sangha_*.db"), key=lambda x: x.stat().st_mtime, reverse=True)
    if backups:
        shutil.copy2(backups[0], DB_PATH)
        return True
    return False

def backup_database():
    """Create a timestamped SQLite backup without changing the live database."""
    if not DB_PATH.exists() or DB_PATH.stat().st_size == 0:
        return None
    target = BACKUP_DIR / f"somice_sangha_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    try:
        source = sqlite3.connect(DB_PATH)
        dest = sqlite3.connect(target)
        with dest:
            source.backup(dest)
        dest.close(); source.close()
        # Keep the newest 10 backups.
        backups = sorted(BACKUP_DIR.glob("somice_sangha_*.db"), key=lambda x: x.stat().st_mtime, reverse=True)
        for old in backups[10:]:
            try: old.unlink()
            except OSError: pass
        return target
    except Exception:
        try:
            if target.exists(): target.unlink()
        except OSError: pass
        return None

restore_latest_backup_if_needed()

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

POSITION_OPTIONS = [
    "เจ้าคณะใหญ่ธรรมยุต", "เจ้าคณะใหญ่มหานิกาย", "เจ้าคณะภาค", "เจ้าคณะหน",
    "เจ้าคณะจังหวัด", "รองเจ้าคณะจังหวัด", "เจ้าคณะอำเภอ", "รองเจ้าคณะอำเภอ",
    "เจ้าคณะตำบล", "รองเจ้าคณะตำบล", "เจ้าอาวาส", "รองเจ้าอาวาส",
    "ผู้ช่วยเจ้าอาวาส", "พระอุปัชฌาย์", "กรรมการมหาเถรสมาคม", "พระเลขานุการ", "อื่น ๆ"
]

def init_db():
    conn = db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS laws (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sort_order INTEGER NOT NULL,
        title TEXT NOT NULL,
        section TEXT NOT NULL,
        content TEXT NOT NULL,
        penalty TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS temples (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        ordination_date TEXT NOT NULL DEFAULT '',
        temple TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'บวชแล้ว',
        source TEXT NOT NULL DEFAULT 'manual',
        created_at TEXT NOT NULL,
        position TEXT NOT NULL DEFAULT ''
    );

    CREATE TABLE IF NOT EXISTS council (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        royal_name TEXT NOT NULL,
        active_date TEXT NOT NULL DEFAULT '',
        temple TEXT NOT NULL DEFAULT '',
        details TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        position TEXT NOT NULL DEFAULT ''
    );

    CREATE TABLE IF NOT EXISTS ordination_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        real_name TEXT NOT NULL,
        age INTEGER NOT NULL,
        temple TEXT NOT NULL,
        chant TEXT NOT NULL,
        kind TEXT NOT NULL,
        birth_temple TEXT NOT NULL,
        reason TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        assigned_preceptor_id INTEGER,
        monastic_name TEXT NOT NULL DEFAULT '',
        ordination_date TEXT NOT NULL DEFAULT '',
        affiliated_temple TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        FOREIGN KEY (assigned_preceptor_id) REFERENCES preceptors(id) ON DELETE SET NULL
    );

    CREATE TABLE IF NOT EXISTS preceptors (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        display_name TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        position TEXT NOT NULL DEFAULT ''
    );

    CREATE TABLE IF NOT EXISTS employees (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        display_name TEXT NOT NULL DEFAULT '',
        total_works INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        position TEXT NOT NULL DEFAULT ''
    );

    CREATE TABLE IF NOT EXISTS works (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        work_count INTEGER NOT NULL,
        image_file TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS study_applications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_id INTEGER,
        name TEXT NOT NULL,
        type TEXT NOT NULL,
        vassa TEXT NOT NULL,
        level TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS preceptor_applications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        vassa TEXT NOT NULL,
        temple TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS prayers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        link TEXT NOT NULL DEFAULT '',
        image_file TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS salary_settings (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        is_open INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE IF NOT EXISTS salary_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_id INTEGER NOT NULL,
        name TEXT NOT NULL,
        temple TEXT NOT NULL,
        total_works INTEGER NOT NULL DEFAULT 0,
        payment_channel TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
    );

    CREATE TABLE IF NOT EXISTS temple_admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
        royal_name TEXT NOT NULL, temple TEXT NOT NULL, position TEXT NOT NULL, employee_id INTEGER, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS promotion_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER, preceptor_id INTEGER, applicant_name TEXT NOT NULL, royal_name TEXT NOT NULL,
        vassa TEXT NOT NULL, temple TEXT NOT NULL, position TEXT NOT NULL, current_rank TEXT NOT NULL, requested_rank TEXT NOT NULL, temple_role TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT '',
        FOREIGN KEY(employee_id) REFERENCES employees(id) ON DELETE CASCADE, FOREIGN KEY(preceptor_id) REFERENCES preceptors(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS defrock_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, reason TEXT NOT NULL, discord_username TEXT NOT NULL, temple TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending', preceptor_id INTEGER, created_at TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS temple_delete_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, temple_id INTEGER NOT NULL, temple_admin_id INTEGER NOT NULL, reason TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS transfer_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, source_temple TEXT NOT NULL, target_temple TEXT NOT NULL, name TEXT NOT NULL, reason TEXT NOT NULL,
        requester_admin_id INTEGER, receiver_admin_id INTEGER, status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS activities (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL UNIQUE, is_open INTEGER NOT NULL DEFAULT 0, question_count INTEGER NOT NULL DEFAULT 0, main_question TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS funeral_participants (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        activity_kind TEXT NOT NULL,
        name TEXT NOT NULL,
        employee_id INTEGER,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at TEXT NOT NULL,
        decided_at TEXT NOT NULL DEFAULT '',
        FOREIGN KEY(employee_id) REFERENCES employees(id) ON DELETE SET NULL
    );
    CREATE TABLE IF NOT EXISTS promotion_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER, applicant_name TEXT NOT NULL, royal_name TEXT NOT NULL, vassa TEXT NOT NULL, temple TEXT NOT NULL,
        position TEXT NOT NULL, current_rank TEXT NOT NULL, requested_rank TEXT NOT NULL, temple_role TEXT NOT NULL, approved_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS activity_submissions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, activity_id INTEGER NOT NULL, name TEXT NOT NULL, royal_name TEXT NOT NULL DEFAULT '', tiktok_link TEXT NOT NULL DEFAULT '', temple TEXT NOT NULL DEFAULT '',
        answer TEXT NOT NULL DEFAULT '', score INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS contact_requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT, royal_name TEXT NOT NULL, subject TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS site_settings (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        site_enabled INTEGER NOT NULL DEFAULT 1,
        input_enabled INTEGER NOT NULL DEFAULT 1,
        attack_lock_until TEXT NOT NULL DEFAULT '',
        attack_lock_reason TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS spam_guard (
        fingerprint TEXT PRIMARY KEY,
        hit_count INTEGER NOT NULL DEFAULT 1,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL
    );
    INSERT OR IGNORE INTO activities(kind,is_open,question_count,main_question) VALUES ('promo',0,0,''),('quiz',0,0,'');
    INSERT OR IGNORE INTO activities(kind,is_open,question_count,main_question) VALUES ('funeral_water',0,0,''),('funeral_cremation',0,0,'');
    """)
    # Small compatibility migrations for older SQLite databases.
    def add_column_if_missing(table, column, definition):
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    add_column_if_missing("temples", "source", "TEXT NOT NULL DEFAULT 'manual'")
    add_column_if_missing("temples", "source_ref", "TEXT NOT NULL DEFAULT ''")
    add_column_if_missing("temples", "position", "TEXT NOT NULL DEFAULT ''")
    add_column_if_missing("council", "position", "TEXT NOT NULL DEFAULT ''")
    add_column_if_missing("preceptors", "position", "TEXT NOT NULL DEFAULT ''")
    # สถานะบุคคลในทะเบียนวัด: ข้อมูลเดิมทั้งหมดให้เป็น "พระ" โดยอัตโนมัติ
    add_column_if_missing("temples", "person_type", "TEXT NOT NULL DEFAULT 'พระ'")
    add_column_if_missing("employees", "position", "TEXT NOT NULL DEFAULT ''")

    # Older builds sometimes made study_applications.employee_id NOT NULL.
    # Rebuild that table so public applications can enter the employee approval queue.
    cols = conn.execute("PRAGMA table_info(study_applications)").fetchall()
    emp_col = next((r for r in cols if r[1] == "employee_id"), None)
    if emp_col and emp_col[3] == 1:
        conn.execute("""CREATE TABLE IF NOT EXISTS study_applications_mig (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER,
            name TEXT NOT NULL, type TEXT NOT NULL, vassa TEXT NOT NULL,
            level TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL,
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
        )""")
        conn.execute("""INSERT INTO study_applications_mig
            (id,employee_id,name,type,vassa,level,status,created_at)
            SELECT id,employee_id,name,type,vassa,level,status,created_at FROM study_applications""")
        conn.execute("DROP TABLE study_applications")
        conn.execute("ALTER TABLE study_applications_mig RENAME TO study_applications")

    conn.execute("INSERT OR IGNORE INTO salary_settings(id, is_open) VALUES (1, 0)")
    conn.execute("INSERT OR IGNORE INTO site_settings(id, site_enabled, input_enabled) VALUES (1, 1, 1)")
    conn.commit()
    conn.close()

# Initialize before handling requests, including Gunicorn/Render.
init_db()

# ------------------------- Extended simulation modules -------------------------
def init_extended_db():
    conn=db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS board_members(
      id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL, side TEXT NOT NULL DEFAULT 'center',
      parent_role TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '', temple TEXT NOT NULL DEFAULT '', photo TEXT NOT NULL DEFAULT '', sort_order INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS chats(
      id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL, actor_a TEXT NOT NULL,
      actor_b TEXT NOT NULL, temple TEXT NOT NULL DEFAULT '', visitor_name TEXT NOT NULL DEFAULT '', closed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS chat_messages(
      id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL, sender TEXT NOT NULL, sender_name TEXT NOT NULL DEFAULT '',
      message TEXT NOT NULL DEFAULT '', image_file TEXT NOT NULL DEFAULT '', audio_file TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
      FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS vinaya_officers(
      id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
      royal_name TEXT NOT NULL, region TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS invitations(
      id INTEGER PRIMARY KEY AUTOINCREMENT, contact_name TEXT NOT NULL, temple TEXT NOT NULL, event_type TEXT NOT NULL,
      event_date TEXT NOT NULL, event_time TEXT NOT NULL, monk_count INTEGER NOT NULL DEFAULT 1, details TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL DEFAULT 'pending', chat_id INTEGER, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS complaints(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, category TEXT NOT NULL, subject TEXT NOT NULL,
      details TEXT NOT NULL, image_file TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', chat_id INTEGER, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS death_requests(
      id INTEGER PRIMARY KEY AUTOINCREMENT, temple_id INTEGER NOT NULL, temple TEXT NOT NULL, name TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS documents(
      id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, image_file TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS announcements(
      id INTEGER PRIMARY KEY AUTOINCREMENT, image_file TEXT NOT NULL, is_open INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS system_announcements(
      id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL DEFAULT 'general', title TEXT NOT NULL,
      content TEXT NOT NULL, image_file TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, is_open INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS blessings(
      id INTEGER PRIMARY KEY CHECK(id=1), is_open INTEGER NOT NULL DEFAULT 0, occasion TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS blessing_entries(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS suggestions(
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, suggestion TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS audit_logs(
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      actor_role TEXT NOT NULL, actor_id TEXT NOT NULL DEFAULT '', actor_name TEXT NOT NULL DEFAULT '',
      action TEXT NOT NULL DEFAULT '', endpoint TEXT NOT NULL DEFAULT '', method TEXT NOT NULL DEFAULT '',
      target_id TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS admin_notifications(
      id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL,
      message TEXT NOT NULL DEFAULT '', target_id TEXT NOT NULL DEFAULT '',
      is_read INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS account_security(
      id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL, account_id TEXT NOT NULL,
      delete_count INTEGER NOT NULL DEFAULT 0, banned_until TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
      UNIQUE(role,account_id)
    );
    CREATE TABLE IF NOT EXISTS chat_users(
      id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS chat_profiles(
      user_id INTEGER PRIMARY KEY, display_name TEXT NOT NULL DEFAULT '', avatar_file TEXT NOT NULL DEFAULT '',
      bio TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
      FOREIGN KEY(user_id) REFERENCES chat_users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS chat_friends(
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, friend_id INTEGER NOT NULL, created_at TEXT NOT NULL,
      UNIQUE(user_id,friend_id),
      FOREIGN KEY(user_id) REFERENCES chat_users(id) ON DELETE CASCADE,
      FOREIGN KEY(friend_id) REFERENCES chat_users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS store_users(
      id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
      display_name TEXT NOT NULL DEFAULT '', avatar_file TEXT NOT NULL DEFAULT '', bio TEXT NOT NULL DEFAULT '',
      is_seller INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS store_products(
      id INTEGER PRIMARY KEY AUTOINCREMENT, seller_id INTEGER NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
      image_file TEXT NOT NULL DEFAULT '', price INTEGER NOT NULL DEFAULT 0, digital_content TEXT NOT NULL DEFAULT '',
      active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
      FOREIGN KEY(seller_id) REFERENCES store_users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS store_purchases(
      id INTEGER PRIMARY KEY AUTOINCREMENT, buyer_id INTEGER NOT NULL, product_id INTEGER NOT NULL, seller_id INTEGER NOT NULL,
      price INTEGER NOT NULL DEFAULT 0, digital_content TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'completed', created_at TEXT NOT NULL,
      FOREIGN KEY(buyer_id) REFERENCES store_users(id) ON DELETE CASCADE,
      FOREIGN KEY(product_id) REFERENCES store_products(id) ON DELETE CASCADE,
      FOREIGN KEY(seller_id) REFERENCES store_users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS store_reviews(
      id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER NOT NULL, buyer_id INTEGER NOT NULL, rating INTEGER NOT NULL,
      text TEXT NOT NULL DEFAULT '', image_file TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
      UNIQUE(product_id,buyer_id),
      FOREIGN KEY(product_id) REFERENCES store_products(id) ON DELETE CASCADE,
      FOREIGN KEY(buyer_id) REFERENCES store_users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS social_users(
      id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
      display_name TEXT NOT NULL, avatar_file TEXT NOT NULL DEFAULT '', bio TEXT NOT NULL DEFAULT '',
      chat_user_id INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS social_posts(
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, caption TEXT NOT NULL DEFAULT '',
      video_file TEXT NOT NULL DEFAULT '', video_duration REAL NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
      FOREIGN KEY(user_id) REFERENCES social_users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS social_post_images(
      id INTEGER PRIMARY KEY AUTOINCREMENT, post_id INTEGER NOT NULL, image_file TEXT NOT NULL, sort_order INTEGER NOT NULL DEFAULT 0,
      FOREIGN KEY(post_id) REFERENCES social_posts(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS social_follows(
      id INTEGER PRIMARY KEY AUTOINCREMENT, follower_id INTEGER NOT NULL, following_id INTEGER NOT NULL, created_at TEXT NOT NULL,
      UNIQUE(follower_id,following_id),
      FOREIGN KEY(follower_id) REFERENCES social_users(id) ON DELETE CASCADE,
      FOREIGN KEY(following_id) REFERENCES social_users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS social_likes(
      id INTEGER PRIMARY KEY AUTOINCREMENT, post_id INTEGER NOT NULL, user_id INTEGER NOT NULL, created_at TEXT NOT NULL,
      UNIQUE(post_id,user_id),
      FOREIGN KEY(post_id) REFERENCES social_posts(id) ON DELETE CASCADE,
      FOREIGN KEY(user_id) REFERENCES social_users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS social_comments(
      id INTEGER PRIMARY KEY AUTOINCREMENT, post_id INTEGER NOT NULL, user_id INTEGER NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL,
      FOREIGN KEY(post_id) REFERENCES social_posts(id) ON DELETE CASCADE,
      FOREIGN KEY(user_id) REFERENCES social_users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS lottery_tickets (
      id INTEGER PRIMARY KEY AUTOINCREMENT, royal_name TEXT NOT NULL, ticket_no TEXT NOT NULL,
      quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity IN (1,2)), payment_status TEXT NOT NULL DEFAULT 'รอชำระ',
      created_at TEXT NOT NULL, paid_at TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS lottery_draws (
      id INTEGER PRIMARY KEY CHECK(id=1), prize1 TEXT NOT NULL DEFAULT '', prize2 TEXT NOT NULL DEFAULT '', prize3 TEXT NOT NULL DEFAULT '',
      last2 TEXT NOT NULL DEFAULT '', first2 TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE IF NOT EXISTS lottery_staff (
      id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, created_at TEXT NOT NULL
    );
    """)
    conn.execute("INSERT OR IGNORE INTO blessings(id,is_open,occasion,created_at) VALUES(1,0,'',?)",(now(),))
    conn.execute("INSERT OR IGNORE INTO lottery_draws(id,updated_at) VALUES(1,?)",(now(),))
    # Exam result support for the existing study table.
    cols={r[1] for r in conn.execute("PRAGMA table_info(study_applications)").fetchall()}
    if 'exam_result' not in cols: conn.execute("ALTER TABLE study_applications ADD COLUMN exam_result TEXT NOT NULL DEFAULT ''")
    if 'temple' not in cols: conn.execute("ALTER TABLE study_applications ADD COLUMN temple TEXT NOT NULL DEFAULT ''")
    for table in ('complaints','invitations'):
        cols2={r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if 'visitor_actor' not in cols2: conn.execute(f"ALTER TABLE {table} ADD COLUMN visitor_actor TEXT NOT NULL DEFAULT ''")
    vin_cols={r[1] for r in conn.execute("PRAGMA table_info(vinaya_officers)").fetchall()}
    if 'content_delete_enabled' not in vin_cols:
        conn.execute("ALTER TABLE vinaya_officers ADD COLUMN content_delete_enabled INTEGER NOT NULL DEFAULT 0")
    social_cols={r[1] for r in conn.execute("PRAGMA table_info(social_users)").fetchall()}
    if 'chat_user_id' not in social_cols:
        conn.execute("ALTER TABLE social_users ADD COLUMN chat_user_id INTEGER")
    conn.commit(); conn.close()

def migrate_security_columns():
    conn=db()
    cols={r[1] for r in conn.execute("PRAGMA table_info(site_settings)").fetchall()}
    if "attack_lock_until" not in cols:
        conn.execute("ALTER TABLE site_settings ADD COLUMN attack_lock_until TEXT NOT NULL DEFAULT ''")
    if "attack_lock_reason" not in cols:
        conn.execute("ALTER TABLE site_settings ADD COLUMN attack_lock_reason TEXT NOT NULL DEFAULT ''")
    conn.execute("INSERT OR IGNORE INTO site_settings(id,site_enabled,input_enabled,attack_lock_until,attack_lock_reason) VALUES(1,1,1,'','')")
    conn.commit(); conn.close()

migrate_security_columns()
init_extended_db()
backup_database()

def funeral_activity(kind):
    conn=db(); row=conn.execute("SELECT * FROM activities WHERE kind=?",(kind,)).fetchone(); conn.close(); return row

def approved_death_exists():
    conn=db(); row=conn.execute("SELECT 1 FROM death_requests WHERE status='approved' LIMIT 1").fetchone(); conn.close(); return bool(row)

# ------------------------- Helpers -------------------------

def site_state():
    conn=db()
    row=conn.execute("SELECT site_enabled,input_enabled,attack_lock_until,attack_lock_reason FROM site_settings WHERE id=1").fetchone()
    conn.close()
    if not row:
        return {"site_enabled":1,"input_enabled":1,"attack_lock_until":"","attack_lock_reason":""}
    return {"site_enabled":int(row["site_enabled"]),"input_enabled":int(row["input_enabled"]),"attack_lock_until":row["attack_lock_until"] or "","attack_lock_reason":row["attack_lock_reason"] or ""}

def set_site_state(site_enabled=None,input_enabled=None,attack_lock_until=None,attack_lock_reason=None):
    state=site_state()
    if site_enabled is None: site_enabled=state["site_enabled"]
    if input_enabled is None: input_enabled=state["input_enabled"]
    if attack_lock_until is None: attack_lock_until=state["attack_lock_until"]
    if attack_lock_reason is None: attack_lock_reason=state["attack_lock_reason"]
    conn=db(); conn.execute("UPDATE site_settings SET site_enabled=?,input_enabled=?,attack_lock_until=?,attack_lock_reason=? WHERE id=1",(int(bool(site_enabled)),int(bool(input_enabled)),attack_lock_until or "",attack_lock_reason or "")); conn.commit(); conn.close()

def clear_attack_lock():
    set_site_state(site_enabled=1,attack_lock_until="",attack_lock_reason="")

def detect_request_burst():
    """Defensive detector: blocks an abusive burst; never sends traffic outward."""
    if request.method not in ("GET","POST"): return False
    if (request.path or "").startswith(("/static/","/uploads/")): return False
    ip=(request.headers.get("X-Forwarded-For","").split(",")[0].strip() or request.remote_addr or "unknown")
    # Count requests per IP in a rolling 10-second window.
    conn=db(); row=conn.execute("SELECT hit_count,first_seen FROM spam_guard WHERE fingerprint=?",(ip,)).fetchone(); now_dt=datetime.now()
    if row:
        try: age=(now_dt-datetime.strptime(row["first_seen"],"%Y-%m-%d %H:%M:%S")).total_seconds()
        except Exception: age=999999
        hits=int(row["hit_count"])+1 if age<=10 else 1
        first= row["first_seen"] if age<=10 else now()
        conn.execute("UPDATE spam_guard SET hit_count=?,first_seen=?,last_seen=? WHERE fingerprint=?",(hits,first,now(),ip))
    else:
        hits=1; conn.execute("INSERT INTO spam_guard(fingerprint,hit_count,first_seen,last_seen) VALUES(?,?,?,?)",(ip,1,now(),ip))
    conn.execute("DELETE FROM spam_guard WHERE last_seen < datetime('now','-10 minutes')")
    locked=False
    if hits>=50:
        until=(now_dt+timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE site_settings SET site_enabled=0,attack_lock_until=?,attack_lock_reason=? WHERE id=1",(until,"ตรวจพบคำขอจำนวนมากผิดปกติ")); locked=True
    conn.commit(); conn.close(); return locked

@app.before_request
def global_site_guard():
    endpoint=request.endpoint or ""
    if endpoint.startswith("admin") or endpoint=="admin_login" or endpoint=="static": return None
    role,account_id=security_key_for_session()
    banned_until=security_status(role,account_id)
    if banned_until: return white_ban_page(banned_until)
    detect_request_burst()
    state=site_state()
    # Automatic lock expires without requiring a public request to know about it.
    if state["attack_lock_until"]:
        try:
            if datetime.now()>=datetime.strptime(state["attack_lock_until"],"%Y-%m-%d %H:%M:%S"):
                clear_attack_lock(); state=site_state()
        except ValueError: pass
    if not state["site_enabled"]:
        return render_template_string("""<!doctype html><html lang='th'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>เว็บไซต์ปิดชั่วคราว</title><style>html,body{margin:0;width:100%;height:100%;background:#fff}.secret{position:fixed;left:50%;bottom:10px;transform:translateX(-50%);width:44px;height:3px;background:#e53935;border-radius:4px;cursor:pointer;opacity:.8}.secret span{display:none;position:absolute;bottom:8px;left:50%;transform:translateX(-50%);white-space:nowrap;background:#fff;border:1px solid #eee;border-radius:8px;padding:5px 8px;color:#333;font:12px Arial}.secret:hover span{display:block}</style></head><body><a class='secret' href='{{url_for("admin_login")}}' aria-label='Admin'><span>เข้าสู่ระบบ Admin</span></a></body></html>""")
    if not state["input_enabled"] and request.method=="POST":
        flash("ขณะนี้ Admin ปิดการกรอกข้อมูลชั่วคราว","error"); return redirect(request.referrer or url_for("home"))
    return None

def _audit_actor():
    role=session.get("role")
    if role=="temple_admin":
        aid=str(session.get("user_id","")); conn=db(); r=conn.execute("SELECT royal_name FROM temple_admins WHERE id=?",(session.get("user_id"),)).fetchone(); conn.close(); return role,aid,(r["royal_name"] if r else "ผู้ดูแลวัด")
    if role=="preceptor":
        aid=str(session.get("user_id","")); conn=db(); r=conn.execute("SELECT display_name,username FROM preceptors WHERE id=?",(session.get("user_id"),)).fetchone(); conn.close(); return role,aid,((r["display_name"] or r["username"]) if r else "พระอุปัชฌาย์")
    if role=="employee":
        aid=str(session.get("user_id","")); conn=db(); r=conn.execute("SELECT display_name,username FROM employees WHERE id=?",(session.get("user_id"),)).fetchone(); conn.close(); return role,aid,((r["display_name"] or r["username"]) if r else "พนักงาน")
    return None,None,None

@app.before_request
def audit_non_admin_activity():
    if request.path.startswith("/static/") or request.method not in ("POST","PUT","PATCH","DELETE"):
        return None
    role,aid,name=_audit_actor()
    if not role:
        return None
    safe={}
    for k,v in request.form.items():
        if k.lower() in {"password","password_hash","_csrf"}:
            continue
        safe[k]=v[:500] if isinstance(v,str) else str(v)
    target=safe.get("id",safe.get("request_id",safe.get("rid","")))
    summary=json.dumps(safe,ensure_ascii=False)[:4000]
    try:
        conn=db(); conn.execute("INSERT INTO audit_logs(actor_role,actor_id,actor_name,action,endpoint,method,target_id,summary,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(role,aid,name,safe.get("action",request.endpoint or "view"),request.endpoint or "",request.method,target,summary,now())); conn.commit(); conn.close()
    except Exception:
        pass
    return None

def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]

def check_csrf():
    token = request.form.get("_csrf", "")
    return secrets.compare_digest(token, session.get("csrf", ""))

# Make the CSRF helper available inside all Jinja templates.
app.jinja_env.globals["csrf_token"] = csrf_token

def require_csrf():
    if not check_csrf():
        abort(400, "Invalid request token")

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if session.get("role") != "admin":
            flash("กรุณาเข้าสู่ระบบผู้ดูแลก่อน", "error")
            return redirect(url_for("admin_login"))
        return fn(*args, **kwargs)
    return wrapper

def employee_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if session.get("role") != "employee":
            flash("กรุณาเข้าสู่ระบบพนักงานก่อน", "error")
            return redirect(url_for("employee_login"))
        return fn(*args, **kwargs)
    return wrapper

def preceptor_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if session.get("role") != "preceptor":
            flash("กรุณาเข้าสู่ระบบพระอุปัชฌาย์ก่อน", "error")
            return redirect(url_for("preceptor_login"))
        return fn(*args, **kwargs)
    return wrapper

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

def save_upload(file_storage, prefix):
    if not file_storage or not file_storage.filename:
        return ""
    if not allowed_file(file_storage.filename):
        raise ValueError("รองรับเฉพาะ PNG, JPG, JPEG, WEBP และ GIF")
    ext = secure_filename(file_storage.filename).rsplit(".", 1)[1].lower()
    filename = f"{prefix}_{secrets.token_hex(8)}.{ext}"
    file_storage.save(UPLOAD_DIR / filename)
    return filename

VIDEO_EXTENSIONS = {"mp4", "webm", "mov", "m4v"}

def save_video_upload(file_storage, prefix="socialvideo"):
    if not file_storage or not file_storage.filename:
        return ""
    safe = secure_filename(file_storage.filename)
    if "." not in safe:
        raise ValueError("ไฟล์วิดีโอไม่ถูกต้อง")
    ext = safe.rsplit(".", 1)[1].lower()
    if ext not in VIDEO_EXTENSIONS:
        raise ValueError("รองรับวิดีโอ MP4, WEBM, MOV และ M4V")
    filename = f"{prefix}_{secrets.token_hex(8)}.{ext}"
    file_storage.save(UPLOAD_DIR / filename)
    return filename

def social_user_row():
    uid=session.get("social_user_id")
    if not uid: return None
    conn=db(); row=conn.execute("SELECT * FROM social_users WHERE id=?",(uid,)).fetchone(); conn.close()
    return row

def require_social_user():
    return bool(social_user_row())

def social_display_name(user_id):
    conn=db(); row=conn.execute("SELECT display_name,username FROM social_users WHERE id=?",(user_id,)).fetchone(); conn.close()
    return (row["display_name"] or row["username"]) if row else "ผู้ใช้"

def sync_social_to_chat(conn, social_id, username, display_name, avatar_file, bio):
    row=conn.execute("SELECT chat_user_id FROM social_users WHERE id=?",(social_id,)).fetchone()
    chat_id=row["chat_user_id"] if row else None
    if chat_id and conn.execute("SELECT id FROM chat_users WHERE id=?",(chat_id,)).fetchone():
        conn.execute("UPDATE chat_profiles SET display_name=?,avatar_file=?,bio=?,updated_at=? WHERE user_id=?",(display_name,avatar_file,bio,now(),chat_id))
    else:
        existing=conn.execute("SELECT id FROM chat_users WHERE username=?",(username,)).fetchone()
        if existing:
            chat_id=existing["id"]
        else:
            cur=conn.execute("INSERT INTO chat_users(username,created_at) VALUES(?,?)",(username,now())); chat_id=cur.lastrowid
        if conn.execute("SELECT 1 FROM chat_profiles WHERE user_id=?",(chat_id,)).fetchone():
            conn.execute("UPDATE chat_profiles SET display_name=?,avatar_file=?,bio=?,updated_at=? WHERE user_id=?",(display_name,avatar_file,bio,now(),chat_id))
        else:
            conn.execute("INSERT INTO chat_profiles(user_id,display_name,avatar_file,bio,updated_at) VALUES(?,?,?,?,?)",(chat_id,display_name,avatar_file,bio,now()))
        conn.execute("UPDATE social_users SET chat_user_id=? WHERE id=?",(chat_id,social_id))
    return chat_id

def next_law_order(conn):
    row = conn.execute("SELECT COALESCE(MAX(sort_order), 0) + 1 AS n FROM laws").fetchone()
    return int(row["n"])

def current_employee():
    if session.get("role") != "employee":
        return None
    conn = db()
    row = conn.execute("SELECT * FROM employees WHERE id=?", (session["user_id"],)).fetchone()
    conn.close()
    return row

# ------------------------- UI -------------------------

CSS = r"""
:root{
  --bg:#f4efe7; --paper:#fffdf9; --ink:#171512; --muted:#6d665e;
  --line:#ddd2c4; --accent:#7a4b24; --accent2:#b98245;
  --good:#2e6b43; --bad:#9a3c32; --shadow:0 10px 30px rgba(45,30,18,.08);
}
*{box-sizing:border-box}
body{margin:0;background:linear-gradient(135deg,#f7f2eb,#eee5d8);color:var(--ink);
font-family:system-ui,-apple-system,"Noto Sans Thai","Tahoma",sans-serif;line-height:1.65}
a{color:inherit;text-decoration:none}
.container{width:min(1120px,92%);margin:auto}
.topbar{position:sticky;top:0;z-index:10;background:rgba(255,253,249,.94);backdrop-filter:blur(10px);
border-bottom:1px solid var(--line)}
.nav{min-height:68px;display:flex;align-items:center;justify-content:space-between;gap:12px}
.brand{font-weight:900;letter-spacing:.2px}.brand small{display:block;font-weight:500;color:var(--muted);font-size:11px}
.navlinks{display:flex;gap:7px;flex-wrap:wrap;justify-content:flex-end}
.navlinks a,.btn{border:1px solid var(--line);border-radius:12px;padding:8px 12px;background:#fff;
font-weight:700;font-size:14px}
.navlinks a:hover,.btn:hover{border-color:var(--accent2);transform:translateY(-1px)}
.hero{padding:54px 0 28px}.hero h1{font-size:clamp(28px,5vw,48px);margin:0 0 10px}
.hero p{color:var(--muted);max-width:780px;margin:0}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;padding:20px 0 44px}
.card{background:rgba(255,253,249,.96);border:1px solid var(--line);border-radius:20px;padding:20px;box-shadow:var(--shadow)}
.card h2,.card h3{margin-top:0}.card p{color:var(--muted)}
.icon{font-size:30px}.cardsmall{min-height:155px;display:flex;flex-direction:column;justify-content:space-between}
.section{padding:30px 0}.sectionhead{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:16px}
.sectionhead h1{margin:0}.muted{color:var(--muted)}
.form{display:grid;gap:13px}.formgrid{display:grid;grid-template-columns:1fr 1fr;gap:14px}
label{font-weight:800;font-size:14px}input,textarea,select{width:100%;border:1px solid #cfc3b5;border-radius:12px;padding:12px;
font:inherit;background:#fff;color:var(--ink);outline:none}textarea{min-height:120px;resize:vertical}
input:focus,textarea:focus,select:focus{border-color:var(--accent2);box-shadow:0 0 0 3px rgba(185,130,69,.12)}
button{cursor:pointer}.btn{display:inline-block}.btn.primary{background:var(--accent);color:#fff;border-color:var(--accent)}
.btn.good{background:#edf7ef;border-color:#a9d0b2}.btn.bad{background:#fff0ee;border-color:#e1aaa3}
.btn.warn{background:#fff8e9;border-color:#e8c786}
.actions{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:8px;flex-wrap:wrap}.inline{display:inline}.tablewrap{overflow:auto}
table{width:100%;border-collapse:collapse;min-width:720px}th,td{padding:12px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{background:#f5eee4}.badge{display:inline-block;padding:3px 9px;border-radius:999px;background:#eee6db;font-size:12px;font-weight:800}
.badge.good{background:#e5f3e8}.badge.bad{background:#f8e3df}.badge.warn{background:#fff1cf}
.flash{margin:15px 0;padding:12px 14px;border-radius:12px;background:#fff;border:1px solid var(--line)}
.flash.error{border-color:#e1aaa3;background:#fff3f1}.flash.success{border-color:#abd1b3;background:#f0faf2}
.login{width:min(460px,92%);margin:60px auto}.login .card{padding:28px}
.adminbar{background:#201b16;color:#fff;padding:10px 0}.adminbar .nav{min-height:48px}.adminbar a{color:#fff}
.list{display:grid;gap:12px}.item{background:#fff;border:1px solid var(--line);border-radius:16px;padding:16px}
.kpi{font-size:30px;font-weight:900}.footer{padding:30px 0 60px;color:var(--muted);text-align:center}
img.preview{max-width:280px;max-height:220px;border-radius:14px;border:1px solid var(--line);display:block;margin-top:8px}
.empty{text-align:center;padding:28px;color:var(--muted)}
.avatar-large{width:110px;height:110px;object-fit:cover;border-radius:50%;border:1px solid var(--line);display:block;margin:0 0 12px}.avatar-empty{display:flex;align-items:center;justify-content:center;background:#f4efe8;font-size:42px}.float-store{position:fixed;right:18px;bottom:22px;width:62px;height:62px;border-radius:50%;z-index:9000;display:flex;align-items:center;justify-content:center;cursor:grab;box-shadow:0 8px 24px rgba(0,0,0,.18);background:#201b16;color:#fff;border:2px solid #fff;touch-action:none;user-select:none}.float-store.dragging{cursor:grabbing}
.social-shell{position:fixed;inset:0;background:#000;color:#fff;z-index:8000;display:flex;flex-direction:column}.social-top{height:58px;display:flex;align-items:center;justify-content:space-between;padding:8px 12px;background:rgba(0,0,0,.55);z-index:3}.social-top .btn{background:rgba(255,255,255,.12);color:#fff;border-color:rgba(255,255,255,.25);padding:7px 11px}.social-feed{flex:1;overflow-y:auto;scroll-snap-type:y mandatory}.social-post{height:calc(100vh - 58px);min-height:520px;position:relative;scroll-snap-align:start;overflow:hidden;background:#111}.social-media,.social-media video,.social-carousel{position:absolute;inset:0;width:100%;height:100%}.social-media video{object-fit:cover;background:#000}.social-carousel{display:flex;overflow-x:auto;scroll-snap-type:x mandatory;scrollbar-width:none}.social-carousel::-webkit-scrollbar{display:none}.social-carousel img{min-width:100%;width:100%;height:100%;object-fit:cover;scroll-snap-align:center}.social-gradient{position:absolute;inset:35% 0 0;background:linear-gradient(transparent,rgba(0,0,0,.85));pointer-events:none}.social-info{position:absolute;left:16px;right:78px;bottom:72px;z-index:2}.social-info p{margin:8px 0;white-space:pre-wrap}.social-user{display:flex;align-items:center;gap:8px}.social-user img{width:38px;height:38px;border-radius:50%;object-fit:cover;border:2px solid #fff}.social-actions{position:absolute;right:12px;bottom:82px;z-index:3;display:flex;flex-direction:column;gap:10px}.social-actions button,.social-actions a{width:48px;min-height:48px;border:0;border-radius:50%;background:rgba(0,0,0,.45);color:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;font-size:20px}.social-actions small{font-size:10px}.social-nav{height:62px;background:#080808;display:flex;align-items:center;justify-content:space-around;border-top:1px solid #333;z-index:5}.social-nav a{color:#aaa;text-align:center;font-size:22px;min-width:90px}.social-nav a span{display:block;font-size:11px}.social-nav a.active{color:#fff}.social-page{padding:20px 0 90px}.social-page .sectionhead h1{flex:1}.social-profile-card{display:flex;flex-direction:column;align-items:flex-start}.social-profile-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:5px;margin-top:16px}.social-thumb{aspect-ratio:1/1;background:#ddd;overflow:hidden}.social-thumb img,.social-thumb video{width:100%;height:100%;object-fit:cover;display:block}.float-video{position:fixed;right:18px;bottom:96px;width:62px;height:62px;border-radius:50%;z-index:9000;display:flex;align-items:center;justify-content:center;cursor:grab;box-shadow:0 8px 24px rgba(0,0,0,.18);background:#111;color:#fff;border:2px solid #fff;touch-action:none;user-select:none}.float-video.dragging{cursor:grabbing}
@media(max-width:800px){.grid{grid-template-columns:1fr 1fr}.formgrid{grid-template-columns:1fr}.nav{align-items:flex-start;padding:10px 0}.navlinks{justify-content:flex-start}}
@media(max-width:540px){.grid{grid-template-columns:1fr}.hero{padding-top:32px}.card{border-radius:16px}.navlinks a{font-size:12px;padding:7px 9px}}
"""

BASE = r"""
<!doctype html><html lang="th"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{{ title }} — พระสงฆ์สมไอซ์</title><style>{{ css|safe }}</style></head>
<body>
<header class="topbar"><div class="container nav">
<a class="brand" href="{{ url_for('home') }}">🙏 พระสงฆ์สมไอซ์<small>ระบบกฎหมายคณะสงฆ์และงานบริหาร</small></a>
<div class="navlinks">
<a href="{{ url_for('laws') }}">📜 กฎหมาย</a><a href="{{ url_for('temples') }}">🏯 ทะเบียนวัด</a>
<a href="{{ url_for('council') }}">🪷 มหาเถรสมาคม</a><a href="{{ url_for('prayers') }}">📖 บทสวด</a>
</div></div></header>
{% if session.get('role') in ['admin','employee','preceptor'] %}
<div class="adminbar"><div class="container nav">
<div>{{ {'admin':'ผู้ดูแลระบบ','employee':'ระบบพนักงาน','preceptor':'ระบบพระอุปัชฌาย์'}[session.get('role')] }}</div>
<div class="navlinks">
{% if session.get('role')=='admin' %}<a href="{{ url_for('admin') }}">หลังบ้าน</a>{% endif %}
{% if session.get('role')=='employee' %}<a href="{{ url_for('employee') }}">หน้าพนักงาน</a>{% endif %}
{% if session.get('role')=='preceptor' %}<a href="{{ url_for('preceptor') }}">หน้าอุปัชฌาย์</a>{% endif %}
<a href="{{ url_for('logout') }}">ออกจากระบบ</a></div></div></div>
{% endif %}
<main class="container">
{% with messages=get_flashed_messages(with_categories=true) %}
{% for category,message in messages %}<div class="flash {{ category }}">{{ message }}</div>{% endfor %}
{% endwith %}
{{ body|safe }}
</main>
{% if not input_enabled and session.get('role') != 'admin' %}<script>document.querySelectorAll('input:not([type="hidden"]):not(.admin-login-input),textarea:not(.admin-login-input),[contenteditable="true']:not(.admin-login-input)').forEach(function(el){el.disabled=true;el.readOnly=true;el.setAttribute('aria-disabled','true');});</script>{% endif %}
<div id="floatStore" class="float-store" title="ร้านค้าออนไลน์">🛍️</div><script>(function(){const b=document.getElementById('floatStore');if(!b)return;let pos;try{pos=JSON.parse(localStorage.getItem('floatStorePos')||'null')}catch(e){}if(pos){b.style.left=pos.x+'px';b.style.top=pos.y+'px';b.style.right='auto';b.style.bottom='auto'}let drag=false,moved=false,sx=0,sy=0,ox=0,oy=0;function down(e){const p=e.touches?e.touches[0]:e;drag=true;moved=false;sx=p.clientX;sy=p.clientY;ox=b.offsetLeft;oy=b.offsetTop;b.classList.add('dragging')}function move(e){if(!drag)return;const p=e.touches?e.touches[0]:e;const dx=p.clientX-sx,dy=p.clientY-sy;if(Math.abs(dx)+Math.abs(dy)>6)moved=true;b.style.left=Math.max(0,Math.min(innerWidth-b.offsetWidth,ox+dx))+'px';b.style.top=Math.max(0,Math.min(innerHeight-b.offsetHeight,oy+dy))+'px';b.style.right='auto';b.style.bottom='auto';if(e.cancelable)e.preventDefault()}function up(){if(!drag)return;drag=false;b.classList.remove('dragging');if(moved)localStorage.setItem('floatStorePos',JSON.stringify({x:b.offsetLeft,y:b.offsetTop}))}b.addEventListener('mousedown',down);addEventListener('mousemove',move);addEventListener('mouseup',up);b.addEventListener('touchstart',down,{passive:false});addEventListener('touchmove',move,{passive:false});addEventListener('touchend',up);b.addEventListener('click',function(){if(!moved)location.href='{{url_for("store_home")}}'})})();</script>
<div id="floatVideo" class="float-video" title="สมไอซ์ Video">📺</div><script>(function(){const b=document.getElementById('floatVideo');if(!b)return;let pos;try{pos=JSON.parse(localStorage.getItem('floatVideoPos')||'null')}catch(e){}if(pos){b.style.left=pos.x+'px';b.style.top=pos.y+'px';b.style.right='auto';b.style.bottom='auto'}let drag=false,moved=false,sx=0,sy=0,ox=0,oy=0;function down(e){const p=e.touches?e.touches[0]:e;drag=true;moved=false;sx=p.clientX;sy=p.clientY;ox=b.offsetLeft;oy=b.offsetTop;b.classList.add('dragging')}function move(e){if(!drag)return;const p=e.touches?e.touches[0]:e;const dx=p.clientX-sx,dy=p.clientY-sy;if(Math.abs(dx)+Math.abs(dy)>6)moved=true;b.style.left=Math.max(0,Math.min(innerWidth-b.offsetWidth,ox+dx))+'px';b.style.top=Math.max(0,Math.min(innerHeight-b.offsetHeight,oy+dy))+'px';b.style.right='auto';b.style.bottom='auto';if(e.cancelable)e.preventDefault()}function up(){if(!drag)return;drag=false;b.classList.remove('dragging');if(moved)localStorage.setItem('floatVideoPos',JSON.stringify({x:b.offsetLeft,y:b.offsetTop}))}b.addEventListener('mousedown',down);addEventListener('mousemove',move);addEventListener('mouseup',up);b.addEventListener('touchstart',down,{passive:false});addEventListener('touchmove',move,{passive:false});addEventListener('touchend',up);b.addEventListener('click',function(){if(!moved)location.href='{{url_for("social_home")}}'})})();</script>
<footer class="footer">พระสงฆ์สมไอซ์ • ระบบตัวอย่างสำหรับใช้งานภายในกลุ่ม</footer>
</body></html>
"""

def page(title, body, **ctx):
    # ทุกฟอร์มที่เกี่ยวกับสังกัดวัดใช้รายการกลางชุดเดียวกัน เพื่อป้องกันการกรอกชื่อวัดไม่ครบ/สะกดไม่ตรงกัน
    ctx.setdefault("temples", TEMPLE_OPTIONS)
    state = site_state()
    ctx.setdefault("input_enabled", bool(state["input_enabled"]))
    rendered = render_template_string(body, **ctx)
    return render_template_string(BASE, title=title, body=rendered, css=CSS, input_enabled=bool(state["input_enabled"]))

# ------------------------- Public -------------------------

@app.get("/")
def home():
    body = """
    <section class="hero">
      <h1>ระบบพระสงฆ์สมไอซ์</h1>
      <p>ศูนย์รวมกฎหมายคณะสงฆ์ ทะเบียน งานบวช การศึกษา ผลงาน และระบบบริหารภายในกลุ่ม</p>
    </section>
    {% if announcement %}<div id="announce" style="display:none;position:fixed;inset:0;background:rgba(0,0,0,.75);z-index:9999;align-items:center;justify-content:center"><div style="position:relative;max-width:95vw;max-height:95vh"><img src="{{url_for('uploaded_file',filename=announcement.image_file)}}" style="max-width:95vw;max-height:90vh;display:block"><button class="btn bad" style="position:absolute;right:5px;top:5px" onclick="document.getElementById('announce').style.display='none';sessionStorage.setItem('announcement_seen_{{announcement.id}}','1')">ปิด</button></div></div><script>if(!sessionStorage.getItem('announcement_seen_{{announcement.id}}'))document.getElementById('announce').style.display='flex';</script>{% endif %}
    {% if funeral_water_open or funeral_cremation_open %}
    <section class="card" style="margin-bottom:18px;border:2px solid #8b5a2b;background:linear-gradient(135deg,#fff8ef,#f4eadc)">
      <h2>🕯️ กิจกรรมสำหรับผู้ร่วมงาน</h2>
      <div class="actions">
        {% if funeral_water_open %}<a class="btn primary" href="{{url_for('funeral_water')}}">💧 ร่วมกิจกรรมรดน้ำศพ</a>{% endif %}
        {% if funeral_cremation_open %}<a class="btn bad" href="{{url_for('funeral_cremation')}}">🔥 ร่วมกิจกรรมฌาปนกิจ</a>{% endif %}
      </div>
    </section>
    {% endif %}
    <section class="grid">
      <a class="card cardsmall" href="{{ url_for('laws') }}"><div><div class="icon">📜</div><h3>กฎหมายคณะสงฆ์</h3><p>อ่านกฎหมายและมาตราที่ผู้ดูแลเพิ่มเข้าระบบ</p></div><b>เปิดดู →</b></a>
      <a class="card cardsmall" href="{{ url_for('temples') }}"><div><div class="icon">🏯</div><h3>ทะเบียนวัด</h3><p>รายชื่อพระ/เณรและสถานะการศึกษา</p></div><b>เปิดดู →</b></a>
      <a class="card cardsmall" href="{{ url_for('council') }}"><div><div class="icon">🪷</div><h3>ทะเบียนมหาเถรสมาคม</h3><p>ข้อมูลราชทินนามและวัดที่ประจำ</p></div><b>เปิดดู →</b></a>
      <a class="card cardsmall" href="{{ url_for('ordination') }}"><div><div class="icon">🙏</div><h3>ระบบบวช</h3><p>ยื่นคำขอบวชเพื่อส่งให้พระอุปัชฌาย์</p></div><b>ยื่นคำขอ →</b></a>
      <a class="card cardsmall" href="{{ url_for('education') }}"><div><div class="icon">📚</div><h3>สมัครเรียนนักธรรมและเปรียญธรรม</h3><p>ส่งใบสมัครเข้าสู่ระบบพนักงาน</p></div><b>สมัคร →</b></a>
      <a class="card cardsmall" href="{{ url_for('employee_login') }}"><div><div class="icon">👨‍💼</div><h3>ระบบพนักงาน</h3><p>ลงผลงาน สมัครเรียน และเบิกเงินเดือน</p></div><b>เข้าสู่ระบบ →</b></a>
      <a class="card cardsmall" href="{{ url_for('preceptor_login') }}"><div><div class="icon">🧘</div><h3>ระบบพระอุปัชฌาย์</h3><p>รับคำขอ อนุมัติ และบันทึกการบวช</p></div><b>เข้าสู่ระบบ →</b></a>
      <a class="card cardsmall" href="{{ url_for('prayers') }}"><div><div class="icon">📖</div><h3>บทสวดมนต์</h3><p>ข้อความ ลิงก์ และรูปบทสวด</p></div><b>เปิดดู →</b></a>
      <a class="card cardsmall" href="{{ url_for('monks_home') }}"><div><div class="icon">🧘‍♂️</div><h3>ระบบพระภิกษุสงฆ์</h3><p>แจ้งสึก ย้ายสังกัด และจัดการวัด</p></div><b>เปิดระบบ →</b></a>
      <a class="card cardsmall" href="{{ url_for('death_report') }}"><div><div class="icon">🕯️</div><h3>แจ้งมรณภาพ</h3><p>แจ้งพระในทะเบียนวัดเพื่อส่งให้ Admin ตรวจสอบและอนุมัติ</p></div><b>แจ้งมรณภาพ →</b></a>
      <a class="card cardsmall" href="{{ url_for('temple_admin_login') }}"><div><div class="icon">🏯</div><h3>ระบบเจ้าอาวาส/ผู้ดูแลวัด</h3><p>จัดการพระในวัดและคำขอย้ายเข้า</p></div><b>เข้าสู่ระบบ →</b></a>
      <a class="card cardsmall" href="{{url_for('announcements')}}"><div><div class="icon">📢</div><h3>ประกาศ{% if announcement_count %} <span class="badge">{{announcement_count}}</span>{% endif %}</h3><p>ประกาศทั่วไปและประกาศเร่งด่วน</p></div><b>ดูประกาศ →</b></a>
      <a class="card cardsmall" href="{{ url_for('admin_login') }}"><div><div class="icon">⚙️</div><h3>ระบบหลังบ้าน</h3><p>จัดการข้อมูลทั้งหมดของระบบ</p></div><b>Admin →</b></a>
      <a class="card cardsmall" href="{{ url_for('lottery_home') }}"><div><div class="icon">🎫</div><h3>สลากออนไลน์</h3><p>สลากจำลอง ใช้เงินในเกมเท่านั้น</p></div><b>เปิดระบบ →</b></a>
      <a class="card cardsmall" href="{{ url_for('board') }}"><div><div class="icon">🏛️</div><h3>บอร์ดบริหาร</h3><p>ตารางคณะบริหารจำลอง</p></div><b>เปิดดู →</b></a>
      <a class="card cardsmall" href="{{ url_for('temple_chat_home') }}"><div><div class="icon">💬</div><h3>แชท 4 วัด</h3><p>ติดต่อและคุยงานภายในระบบ</p></div><b>เปิดแชท →</b></a>
      <a class="card cardsmall" href="{{ url_for('my_chats') }}"><div><div class="icon">💬</div><h3>แชทของฉัน</h3><p>ดูแชทที่รับเรื่อง/รับงานแล้ว</p></div><b>ดูข้อความ →</b></a>
      <a class="card cardsmall" href="{{ url_for('invitation') }}"><div><div class="icon">🙏</div><h3>ติดต่อกิจนิมนต์</h3><p>ส่งคำขอนิมนต์ไปยังวัด</p></div><b>ติดต่อ →</b></a>
      <a class="card cardsmall" href="{{ url_for('complaint') }}"><div><div class="icon">📩</div><h3>ติดต่อร้องเรียน</h3><p>ติดต่อทั่วไปหรือแจ้งพฤติกรรม</p></div><b>เปิดฟอร์ม →</b></a>
      <a class="card cardsmall" href="{{ url_for('vinaya_login') }}"><div><div class="icon">🛡️</div><h3>ระบบตรวจสอบพระวินยาธิการ</h3><p>เข้าได้เมื่อ Admin อนุญาต</p></div><b>เข้าสู่ระบบ →</b></a>
      <a class="card cardsmall" href="{{ url_for('blessing') }}"><div><div class="icon">🌼</div><h3>ลงทะเบียนถวายพระพร</h3><p>เปิดใช้ตามวันสำคัญ</p></div><b>เปิดดู →</b></a>
      <a class="card cardsmall" href="{{ url_for('suggestion') }}"><div><div class="icon">💡</div><h3>เสนอแนะ</h3><p>ส่งข้อเสนอให้ Admin</p></div><b>เสนอ →</b></a>
    </section>
    <section class="card" style="margin-top:18px"><h2>💬 โปรไฟล์แชท</h2><p>สมัครบัญชีแชทและจัดการโปรไฟล์ของคุณ</p><div class="actions"><a class="btn primary" href="{{url_for('chat_profile')}}">โปรไฟล์แชท</a><a class="btn" href="{{url_for('my_chats')}}">ประวัติแชท</a><a class="btn" href="{{url_for('chat_friends')}}">เพื่อน</a></div></section>
    <section class="card" style="margin-top:18px"><h2>🛍️ ร้านค้าออนไลน์</h2><p>สินค้าดิจิทัล เช่น รหัสเกม และของออนไลน์ในระบบจำลอง</p><a class="btn primary" href="{{url_for('store_home')}}">เปิดร้านค้า</a></section>
    {% if trending %}<section class="section"><h2>🔥 สินค้าที่มีรีวิวมาก</h2><div class="grid">{% for x in trending %}<a class="card cardsmall" href="{{url_for('store_product',product_id=x.id)}}">{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<h3>{{x.name}}</h3><p>{{x.price}} บาท • ⭐ {{x.review_count}} รีวิว</p></a>{% endfor %}</div></section>{% endif %}
    """
    conn=db(); announcement=conn.execute("SELECT * FROM announcements WHERE is_open=1 ORDER BY id DESC LIMIT 1").fetchone(); announcement_count=conn.execute("SELECT COUNT(*) n FROM system_announcements WHERE is_open=1").fetchone()["n"]; trending=conn.execute("SELECT p.*,u.username seller,COUNT(r.id) review_count FROM store_products p JOIN store_users u ON u.id=p.seller_id LEFT JOIN store_reviews r ON r.product_id=p.id WHERE p.active=1 GROUP BY p.id ORDER BY review_count DESC,p.id DESC LIMIT 6").fetchall(); fw=conn.execute("SELECT * FROM activities WHERE kind='funeral_water'").fetchone(); fc=conn.execute("SELECT * FROM activities WHERE kind='funeral_cremation'").fetchone(); conn.close(); return page("หน้าแรก", body, announcement=announcement,announcement_count=announcement_count,trending=trending,funeral_water_open=bool(fw and fw["is_open"]),funeral_cremation_open=bool(fc and fc["is_open"]))

@app.get("/laws")
def laws():
    conn=db(); rows=conn.execute("SELECT * FROM laws ORDER BY sort_order,id").fetchall(); conn.close()
    body="""
    <section class="section"><div class="sectionhead"><h1>📜 กฎหมายคณะสงฆ์</h1><span class="badge">{{ laws|length }} รายการ</span></div>
    <div class="list">
    {% for x in laws %}<article class="item"><h2>{{ x.sort_order }}. {{ x.title }}</h2><p><b>มาตรา:</b> {{ x.section }}</p><p style="white-space:pre-wrap">{{ x.content }}</p>{% if x.penalty %}<p><b>โทษ/ความผิด:</b> {{ x.penalty }}</p>{% endif %}</article>
    {% else %}<div class="card empty">ยังไม่มีข้อมูลกฎหมาย</div>{% endfor %}</div></section>"""
    return page("กฎหมายคณะสงฆ์",body,laws=rows)

@app.route("/temples")
def temples():
    """ทะเบียนวัดแบบแยกตาม 4 วัด พร้อมสรุปจำนวน โดยไม่เปลี่ยนข้อมูลเดิม"""
    conn=db()
    rows=conn.execute("SELECT * FROM temples WHERE status!='มรณภาพ' ORDER BY temple, id DESC").fetchall()
    death_count=conn.execute("SELECT COUNT(*) n FROM temples WHERE status='มรณภาพ'").fetchone()["n"]
    grouped=[]
    for t in TEMPLE_OPTIONS:
        grouped.append({
            "name": t,
            "rows": [r for r in rows if r["temple"]==t],
            "count": conn.execute("SELECT COUNT(*) n FROM temples WHERE temple=? AND status!='มรณภาพ'", (t,)).fetchone()["n"]
        })
    total=len(rows)
    defrock_count=conn.execute("SELECT COUNT(*) n FROM temples WHERE status LIKE '%สึก%'").fetchone()["n"]
    conn.close()
    body="""
    <section class="section">
      <div class="sectionhead">
        <div><h1>🏯 ทะเบียนวัด</h1><p class="muted">แยกรายชื่อพระและเณรตามสังกัดวัด พร้อมจำนวนแต่ละวัดและจำนวนรวม</p></div>
        <a class="btn" href="{{url_for('home')}}">← หน้าแรก</a>
      </div>
      <section class="grid" style="margin-bottom:18px">
        <div class="card cardsmall"><h3>👥 พระ/เณรรวม</h3><div class="kpi">{{total}}</div></div>
        <div class="card cardsmall"><h3>🕯️ มรณภาพ</h3><div class="kpi">{{death_count}}</div></div>
        <div class="card cardsmall"><h3>📜 บันทึกสึก</h3><div class="kpi">{{defrock_count}}</div></div>
      </section>
      {% for g in grouped %}
      <section class="card" style="margin-bottom:18px">
        <div class="sectionhead"><h2>🏯 {{g.name}}</h2><span class="badge">{{g.count}} รูป/องค์</span></div>
        {% if g.rows %}
        <div class="tablewrap"><table>
          <tr><th>#</th><th>ประเภท</th><th>ชื่อ/ฉายา</th><th>วันที่บวช</th><th>ตำแหน่ง</th><th>สถานะ</th></tr>
          {% for x in g.rows %}
          <tr><td>{{loop.index}}</td><td><span class="badge">{{x.person_type or 'พระ'}}</span></td><td>{{x.name}}</td><td>{{x.ordination_date or '-'}}</td><td>{{x.position or '-'}}</td><td><span class="badge">{{x.status}}</span></td></tr>
          {% endfor %}
        </table></div>
        {% else %}<div class="empty">ยังไม่มีรายชื่อในวัดนี้</div>{% endif %}
      </section>
      {% endfor %}
    </section>
    """
    return page("ทะเบียนวัด", body, grouped=grouped, total=total, death_count=death_count, defrock_count=defrock_count)

@app.get("/council")
def council():
    conn=db(); rows=conn.execute("SELECT * FROM council ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🪷 ทะเบียนมหาเถรสมาคม</h1><div class="list">
    {% for x in rows %}<article class="item"><h2>{{ x.royal_name }}</h2><p><b>วันที่ประจำ:</b> {{ x.active_date or '-' }}</p><p><b>วัด:</b> {{ x.temple }}</p><p style="white-space:pre-wrap">{{ x.details }}</p></article>
    {% else %}<div class="card empty">ยังไม่มีข้อมูล</div>{% endfor %}</div></section>"""
    return page("ทะเบียนมหาเถรสมาคม",body,rows=rows)

@app.route("/ordination", methods=["GET","POST"])
def ordination():
    if request.method=="POST":
        require_csrf()
        try:
            age=int(request.form.get("age","0"))
        except ValueError: age=0
        fields=["real_name","temple","chant","kind","birth_temple","reason"]
        if not request.form.get("real_name") or age < 1 or any(not request.form.get(f) for f in fields):
            flash("กรอกข้อมูลระบบบวชให้ครบ", "error")
        else:
            conn=db()
            real_name=request.form["real_name"].strip()
            temple=request.form["temple"].strip()
            chant=request.form["chant"].strip()
            kind=request.form["kind"].strip()
            birth_temple=request.form["birth_temple"].strip()
            reason=request.form["reason"].strip()
            if age < 1 or age > 120 or chant not in ("ได้","ไม่ได้") or kind not in ("พระ","เณร"):
                flash("ข้อมูลอายุ/ตัวเลือกไม่ถูกต้อง", "error")
            else:
                conn.execute("""INSERT INTO ordination_requests
                (real_name,age,temple,chant,kind,birth_temple,reason,status,created_at)
                VALUES(?,?,?,?,?,?,?, 'pending', ?)""",
                (real_name,age,temple,chant,kind,birth_temple,reason,now()))
                conn.commit(); flash("ส่งคำขอบวชเรียบร้อยแล้ว","success")
        return redirect(url_for("ordination"))
    conn=db(); rows=conn.execute("SELECT real_name,kind,status,created_at FROM ordination_requests ORDER BY id DESC LIMIT 20").fetchall(); conn.close()
    body="""<section class="section"><h1>🙏 ระบบบวช</h1><div class="card"><form class="form" method="post">
    <input type="hidden" name="_csrf" value="{{ csrf_token() }}"><div class="formgrid">
    <div><label>1. ชื่อจริง</label><input name="real_name" required></div>
    <div><label>2. อายุ</label><input name="age" type="number" min="1" max="120" required></div>
    <div><label>3. สังกัดวัด</label><select name="temple" required>{% for t in temples %}<option value="{{t}}">{{t}}</option>{% endfor %}</select></div>
    <div><label>4. ท่องบทสวดได้</label><select name="chant"><option>ได้</option><option>ไม่ได้</option></select></div>
    <div><label>5. สถานะบวช</label><select name="kind"><option>พระ</option><option>เณร</option></select></div>
    <div><label>6. วัดเกิด</label><input name="birth_temple" required></div></div>
    <div><label>7. เหตุผล</label><textarea name="reason" required></textarea></div>
    <button class="btn primary" type="submit">ยืนยันส่งคำขอบวช</button></form></div>
    <h2>สถานะคำขอล่าสุด</h2><div class="list">{% for x in rows %}<div class="item"><b>{{x.real_name}}</b> • {{x.kind}} <span class="badge">{{x.status}}</span></div>{% else %}<div class="empty">ยังไม่มีคำขอ</div>{% endfor %}</div></section>"""
    return page("ระบบบวช",body,rows=rows)

@app.route("/education", methods=["GET","POST"])
def education():
    if request.method=="POST":
        require_csrf()
        conn=db()
        name=request.form.get("name","").strip(); typ=request.form.get("type","").strip(); vassa=request.form.get("vassa","").strip(); level=request.form.get("level","").strip()
        if not name or typ not in ("นักธรรม","เปรียญธรรม") or not vassa or not level:
            conn.close(); flash("กรอกข้อมูลสมัครเรียนให้ครบและถูกต้อง","error")
        else:
            dup=conn.execute("SELECT id FROM study_applications WHERE employee_id IS NULL AND name=? AND type=? AND level=? AND status='pending'",(name,typ,level)).fetchone()
            if dup:
                conn.close(); flash("มีใบสมัครเดียวกันที่กำลังรออนุมัติอยู่แล้ว","error")
            else:
                conn.execute("""INSERT INTO study_applications(employee_id,name,type,vassa,level,status,created_at)
                VALUES(NULL,?,?,?,?, 'pending', ?)""",
                (name,typ,vassa,level,now()))
                conn.commit(); conn.close(); flash("ส่งใบสมัครเข้าสู่ระบบพนักงานแล้ว","success")
        return redirect(url_for("education"))
    # Public form intentionally permits application without employee login; employee_id is linked later by admin/employee.
    body="""<section class="section"><h1>📚 สมัครเรียนนักธรรมและเปรียญธรรม</h1>
    <div class="grid">
    <div class="card"><h2>สมัครนักธรรม</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}">
    <input type="hidden" name="type" value="นักธรรม"><label>ชื่อ</label><input name="name" required><label>พรรษา</label><input name="vassa" required>
    <label>ชั้นธรรมที่สมัคร</label><select name="level" required><option value="ตรี">ตรี</option><option value="โท">โท</option><option value="เอก">เอก</option></select><button class="btn primary">ส่งสมัครนักธรรม</button></form></div>
    <div class="card"><h2>สมัครเปรียญธรรม</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}">
    <input type="hidden" name="type" value="เปรียญธรรม"><label>ชื่อ</label><input name="name" required><label>พรรษา</label><input name="vassa" required>
    <label>ชั้นที่จะสมัคร</label><select name="level" required>{% for lv in ["1-2","3","4","5","6","7","8","9"] %}<option value="{{lv}}">{{lv}}</option>{% endfor %}</select><button class="btn primary">ส่งสมัครเปรียญธรรม</button></form></div></div></section>"""
    return page("สมัครเรียน",body)

@app.get("/prayers")
def prayers():
    conn=db(); rows=conn.execute("SELECT * FROM prayers ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>📖 บทสวดมนต์</h1><div class="list">
    {% for x in rows %}<article class="item"><h2>{{x.title}}</h2>{% if x.body %}<p style="white-space:pre-wrap">{{x.body}}</p>{% endif %}
    {% if x.link %}<p><a class="btn" href="{{x.link}}" target="_blank" rel="noopener">เปิดลิงก์หนังสือสวดมนต์</a></p>{% endif %}
    {% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}" alt="บทสวด">{% endif %}</article>
    {% else %}<div class="card empty">ยังไม่มีบทสวดมนต์</div>{% endfor %}</div></section>"""
    return page("บทสวดมนต์",body,rows=rows)

@app.get("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(UPLOAD_DIR, filename)

# ------------------------- Admin -------------------------

@app.route("/admin/login", methods=["GET","POST"])
def admin_login():
    if request.method=="POST":
        require_csrf()
        if request.form.get("username")==ADMIN_USER and x_admin_ok(request.form.get("password","")):
            session.clear(); session["role"]="admin"; session["csrf"]=secrets.token_urlsafe(24)
            flash("เข้าสู่ระบบผู้ดูแลแล้ว","success"); return redirect(url_for("admin"))
        flash("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง","error")
    body="""<section class="login"><div class="card"><h1>⚙️ เข้าสู่ระบบหลังบ้าน</h1>
    <form class="form admin-login-form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}">
    <label>ชื่อผู้ใช้</label><input class="admin-login-input" name="username" autocomplete="username" required><label>รหัส</label><input class="admin-login-input" name="password" type="password" autocomplete="current-password" required>
    <button class="btn primary">เข้าสู่ระบบ</button></form></div></section>"""
    return page("Admin Login",body)

@app.get("/admin/logout")
def admin_logout():
    session.clear(); return redirect(url_for("home"))

@app.get("/logout")
def logout():
    session.clear(); return redirect(url_for("home"))

@app.route("/admin/site-control", methods=["GET","POST"])
@admin_required
def admin_site_control():
    if request.method == "POST":
        require_csrf()
        action = request.form.get("action")
        if action == "site_off":
            backup_database(); set_site_state(site_enabled=0)
            flash("ปิดเว็บไซต์ชั่วคราวแล้ว — เฉพาะ Admin ที่ยังเข้าสู่ระบบได้", "success")
        elif action == "site_on":
            clear_attack_lock(); backup_database()
            flash("เปิดใช้งานเว็บไซต์แล้ว", "success")
        elif action == "backup_now":
            backup_database(); flash("สำรองฐานข้อมูลแล้ว", "success")
        elif action == "inputs_off":
            set_site_state(input_enabled=0)
            flash("ปิดการกรอกข้อมูลทุกช่องแล้ว", "success")
        elif action == "inputs_on":
            set_site_state(input_enabled=1)
            flash("เปิดการกรอกข้อมูลทุกช่องแล้ว", "success")
        return redirect(url_for("admin_site_control"))
    state = site_state()
    body="""<section class="section"><h1>🛠️ ควบคุมการใช้งานเว็บไซต์</h1>
    <div class="card"><h2>🌐 สถานะเว็บไซต์</h2>
    <p>สถานะปัจจุบัน: <b>{{ 'เปิดใช้งาน' if state.site_enabled else 'ปิดชั่วคราว' }}</b></p>
    <form method="post" style="display:inline-block"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn bad" name="action" value="site_off">ปิดชั่วคราว</button></form>
    <form method="post" style="display:inline-block"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn good" name="action" value="site_on">เปิดใช้งานเว็บไซต์</button></form></div>
    <div class="card"><h2>⌨️ การกรอกข้อมูล</h2>
    <p>สถานะปัจจุบัน: <b>{{ 'เปิดใช้งาน' if state.input_enabled else 'ปิดใช้งาน' }}</b></p>
    <p>เมื่อปิด ระบบจะล็อกช่องข้อความและป้องกันการส่งแบบฟอร์มจากผู้ใช้ทั่วไป Admin ยังใช้งานได้ตามปกติ</p>
    <form method="post" style="display:inline-block"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn bad" name="action" value="inputs_off">ปิดใช้งาน</button></form>
    <form method="post" style="display:inline-block"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn good" name="action" value="inputs_on">เปิดใช้งาน</button></form></div>
    <div class="card"><h2>🛡️ ป้องกันการยิงคำขอรัว</h2><p>ระบบจะตรวจจับคำขอจำนวนมากผิดปกติจากแหล่งเดียว และปิดหน้าเว็บสาธารณะชั่วคราวอัตโนมัติ โดยไม่ส่งคำขอกลับไปยังผู้โจมตี</p>{% if state.attack_lock_reason %}<p><b>{{state.attack_lock_reason}}</b> • {{state.attack_lock_until}}</p>{% endif %}</div>
    <div class="card"><h2>💾 สำรองข้อมูล</h2><p>ระบบเก็บสำเนา SQLite ล่าสุดไว้สูงสุด 10 ชุด และหากฐานข้อมูลหลักหาย/ว่าง ระบบจะพยายามกู้จากสำเนาล่าสุดโดยอัตโนมัติ</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn primary" name="action" value="backup_now">สำรองฐานข้อมูลตอนนี้</button></form></div>
    </section>"""
    return page("ควบคุมเว็บไซต์",body,state=state)

@app.get("/admin")
@admin_required
def admin():
    conn=db()
    counts={
        "system_announcements":conn.execute("SELECT COUNT(*) n FROM system_announcements WHERE is_open=1").fetchone()["n"],
        "laws":conn.execute("SELECT COUNT(*) n FROM laws").fetchone()["n"],
        "temples":conn.execute("SELECT COUNT(*) n FROM temples").fetchone()["n"],
        "ord":conn.execute("SELECT COUNT(*) n FROM ordination_requests WHERE status='pending'").fetchone()["n"],
        "works":conn.execute("SELECT COUNT(*) n FROM works WHERE status='pending'").fetchone()["n"],
        "study":conn.execute("SELECT COUNT(*) n FROM study_applications WHERE status='pending'").fetchone()["n"],
        "preapp":conn.execute("SELECT COUNT(*) n FROM preceptor_applications WHERE status='pending'").fetchone()["n"],
        "salary":conn.execute("SELECT COUNT(*) n FROM salary_requests WHERE status='pending'").fetchone()["n"],
        "promotion":conn.execute("SELECT COUNT(*) n FROM promotion_requests WHERE status='pending'").fetchone()["n"],
        "defrock":conn.execute("SELECT COUNT(*) n FROM defrock_requests WHERE status='pending'").fetchone()["n"],
        "contact":conn.execute("SELECT COUNT(*) n FROM contact_requests WHERE status='pending'").fetchone()["n"],
        "deaths":conn.execute("SELECT COUNT(*) n FROM death_requests WHERE status='pending'").fetchone()["n"],
        "notifications":conn.execute("SELECT COUNT(*) n FROM admin_notifications WHERE is_read=0").fetchone()["n"],
    }
    conn.close()
    body="""<section class="hero"><h1>⚙️ หลังบ้านผู้ดูแล</h1><p>จัดการข้อมูลและคำขอของระบบพระสงฆ์สมไอซ์</p></section>
    <section class="grid">
    <a class="card cardsmall" href="{{url_for('admin_system_announcements')}}"><h3>📢 ระบบประกาศข่าวสาร</h3><div class="kpi">{{c.system_announcements}}</div><span>ประกาศทั่วไป / เร่งด่วน / ปรับปรุง</span></a>
    <a class="card cardsmall" href="{{url_for('admin_laws')}}"><h3>📜 จัดการกฎหมาย</h3><div class="kpi">{{c.laws}}</div><span>เพิ่ม/ลบ/เรียงลำดับ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_temple')}}"><h3>🏯 จัดการทะเบียนวัด</h3><div class="kpi">{{c.temples}}</div><span>เพิ่มบุคคลเข้าวัด</span></a>
    <a class="card cardsmall" href="{{url_for('admin_council')}}"><h3>🪷 จัดการมหาเถรสมาคม</h3><span>เพิ่ม/ลบข้อมูล</span></a>
    <a class="card cardsmall" href="{{url_for('admin_ordination')}}"><h3>🙏 คำขอบวช</h3><div class="kpi">{{c.ord}}</div><span>มอบหมายอุปัชฌาย์</span></a>
    <a class="card cardsmall" href="{{url_for('admin_employees')}}"><h3>👨‍💼 ระบบพนักงาน</h3><span>เพิ่มบัญชีพนักงาน</span></a>
    <a class="card cardsmall" href="{{url_for('admin_works')}}"><h3>🏆 อนุมัติผลงาน</h3><div class="kpi">{{c.works}}</div><span>อนุมัติ/ปฏิเสธ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_study')}}"><h3>📚 ใบสมัครเรียน</h3><div class="kpi">{{c.study}}</div><span>พนักงานเป็นผู้อนุมัติ • Admin ตรวจสอบ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_preceptor')}}"><h3>🧘 ระบบพระอุปัชฌาย์</h3><div class="kpi">{{c.preapp}}</div><span>บัญชี/สมัครอุปัชฌาย์</span></a>
    <a class="card cardsmall" href="{{url_for('admin_prayers')}}"><h3>📖 บทสวดมนต์</h3><span>ข้อความ/ลิงก์/รูป</span></a>
    <a class="card cardsmall" href="{{url_for('admin_salary')}}"><h3>💰 เงินเดือน</h3><div class="kpi">{{c.salary}}</div><span>เปิด/ปิดและอนุมัติคำขอ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_temple_admins')}}"><h3>🏯 เพิ่มเจ้าอาวาส/ผู้ดูแลวัด</h3><span>สร้างบัญชี 4 วัด</span></a>
    <a class="card cardsmall" href="{{url_for('admin_promotion')}}"><h3>🎖️ อนุมัติเลื่อนสมณศักดิ์</h3><div class="kpi">{{c.promotion}}</div><span>อนุมัติ/ไม่อนุมัติ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_defrock')}}"><h3>🧘 คำขอสึก</h3><div class="kpi">{{c.defrock}}</div><span>ส่งต่อให้อุปัชฌาย์</span></a>
    <a class="card cardsmall" href="{{url_for('admin_temple_requests')}}"><h3>🏯 คำขอลบ/ย้ายวัด</h3><span>ตรวจสอบคำขอจากวัด</span></a>
    <a class="card cardsmall" href="{{url_for('admin_activities')}}"><h3>🎯 จัดกิจกรรม</h3><span>เปิด/ปิดกิจกรรมและรับคำขอ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_funeral_activities')}}"><h3>🕯️ กิจกรรมรดน้ำศพ / ฌาปนกิจ</h3><span>เริ่ม/หยุดกิจกรรมและจัดการผู้เข้าร่วม</span></a>
    <a class="card cardsmall" href="{{url_for('admin_contacts')}}"><h3>📩 คำขอติดต่อ Admin</h3><div class="kpi">{{c.contact}}</div><span>ดำเนินการ/ปฏิเสธ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_board')}}"><h3>🏛️ คณะบริหารคณะสงฆ์</h3><span>เพิ่ม/แก้ไข/ลบตำแหน่งและรายชื่อ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_vinaya')}}"><h3>🛡️ ระบบพระวินยาธิการ</h3><span>สร้างบัญชีและอนุญาตการตรวจสอบ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_invitations')}}"><h3>🙏 กิจนิมนต์</h3><span>ดูคำขอและสถานะแชท</span></a>
    <a class="card cardsmall" href="{{url_for('admin_complaints')}}"><h3>📩 ร้องเรียน/ติดต่อ</h3><span>รับเรื่องหรือไม่รับเรื่อง</span></a>
    <a class="card cardsmall" href="{{url_for('admin_deaths')}}"><h3>🕯️ อนุมัติมรณภาพ</h3><div class="kpi">{{c.deaths}}</div><span>คำขอรออนุมัติ • ตรวจสอบก่อนย้ายออกทะเบียน</span></a>
    <a class="card cardsmall" href="{{url_for('admin_documents')}}"><h3>📜 เก็บเอกสารตราตั้ง</h3><span>เพิ่ม/แก้ไข/ลบเอกสาร</span></a>
    <a class="card cardsmall" href="{{url_for('admin_announcement')}}"><h3>📣 ประกาศหรือโฆษณา</h3><span>รูปเต็มหน้าจอเมื่อเข้าเว็บ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_blessing')}}"><h3>🌼 ลงทะเบียนถวายพระพร</h3><span>เปิด/ปิดและดูรายชื่อ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_suggestions')}}"><h3>💡 คำขอเสนอ</h3><span>อ่านและลบข้อเสนอ</span></a>
    <a class="card cardsmall" href="{{url_for('admin_social')}}"><h3>📺 ระบบวิดีโอ</h3><span>จัดการบัญชีและลบโพสต์</span></a>
    <a class="card cardsmall" href="{{url_for('admin_site_control')}}"><h3>🛠️ ปิดใช้งานเว็บไซต์/ช่องกรอก</h3><span>เปิด-ปิดเว็บไซต์และการกรอกข้อมูล</span></a>
    <a class="card cardsmall" href="{{url_for('admin_lottery')}}"><h3>🎫 ระบบสลากออนไลน์</h3><span>จัดการรายการและสถานะชำระเงิน</span></a>
    <a class="card cardsmall" href="{{url_for('admin_lottery_staff')}}"><h3>👤 พนักงานจัดการสลาก</h3><span>เพิ่ม/ลบบัญชีเจ้าหน้าที่</span></a>
    <a class="card cardsmall" href="{{url_for('admin_notifications')}}"><h3>🔔 การแจ้งเตือน Admin</h3><div class="kpi">{{c.notifications}}</div><span>คำขอและเหตุการณ์ใหม่</span></a>
    </section>"""
    return page("หลังบ้าน",body,c=counts)

def notify_admin(kind, title, message, target_id=""):
    conn=db()
    conn.execute("INSERT INTO admin_notifications(kind,title,message,target_id,created_at) VALUES(?,?,?,?,?)",(kind,title,message,str(target_id),now()))
    conn.commit(); conn.close()

@app.route("/admin/notifications",methods=["GET","POST"])
@admin_required
def admin_notifications():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="read":
            conn.execute("UPDATE admin_notifications SET is_read=1 WHERE id=?",(int(request.form.get("id",0)),))
        elif action=="read_all":
            conn.execute("UPDATE admin_notifications SET is_read=1 WHERE is_read=0")
        elif action=="delete":
            conn.execute("DELETE FROM admin_notifications WHERE id=?",(int(request.form.get("id",0)),))
        conn.commit()
    rows=conn.execute("SELECT * FROM admin_notifications ORDER BY id DESC LIMIT 200").fetchall()
    conn.execute("UPDATE admin_notifications SET is_read=1"); conn.commit(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>🔔 การแจ้งเตือน Admin</h1><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn" name="action" value="read_all">อ่านทั้งหมด</button></form></div><div class="list">{% for x in rows %}<article class="item" style="opacity:{{1 if not x.is_read else 0.65}}"><b>{{x.title}}</b><p>{{x.message}}</p><small>{{x.created_at}}</small><div class="actions">{% if not x.is_read %}<form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="read">อ่านแล้ว</button></form>{% endif %}<form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad" name="action" value="delete">ลบ</button></form></div></article>{% else %}<div class="empty">ยังไม่มีการแจ้งเตือน</div>{% endfor %}</div></section>"""
    return page("การแจ้งเตือน Admin",body,rows=rows)

@app.route("/lottery", methods=["GET","POST"])
def lottery_home():
    conn=db()
    if request.method=="POST":
        require_csrf(); royal_name=request.form.get("royal_name","").strip(); ticket_no=request.form.get("ticket_no","").strip()
        try: qty=int(request.form.get("quantity","1"))
        except ValueError: qty=0
        if not royal_name or not ticket_no.isdigit() or len(ticket_no)!=3 or qty not in (1,2):
            conn.close(); flash("กรุณากรอกชื่อ เลข 3 หลัก และเลือกจำนวน 1 หรือ 2 ใบ", "error"); return redirect(url_for("lottery_home"))
        conn.execute("INSERT INTO lottery_tickets(royal_name,ticket_no,quantity,payment_status,created_at) VALUES(?,?,?,?,?)",(royal_name,ticket_no,qty,"รอชำระ",now()))
        conn.commit(); conn.close(); flash("บันทึกคำสั่งซื้อแล้ว สถานะเริ่มต้นคือรอชำระ", "success"); return redirect(url_for("lottery_home"))
    draw=conn.execute("SELECT * FROM lottery_draws WHERE id=1").fetchone(); conn.close()
    q=request.args.get("q","").strip(); results=[]
    if q:
        c=db(); results=c.execute("SELECT * FROM lottery_tickets WHERE royal_name LIKE ? ORDER BY id DESC",('%'+q+'%',)).fetchall(); c.close()
    number=request.args.get("number","").strip(); check=None
    if number.isdigit() and len(number)==3:
        msgs=[]
        if draw and draw["prize1"]==number: msgs.append("ถูกรางวัลที่ 1 — 20 บาทในเกม")
        if draw and draw["prize2"]==number: msgs.append("ถูกรางวัลที่ 2 — 15 บาทในเกม")
        if draw and draw["prize3"]==number: msgs.append("ถูกรางวัลที่ 3 — 10 บาทในเกม")
        if draw and draw["last2"] and number[-2:]==draw["last2"]: msgs.append("ถูกเลขท้าย 2 ตัว — 5 บาทในเกม")
        if draw and draw["first2"] and number[:2]==draw["first2"]: msgs.append("ถูกเลขหน้า 2 ตัว — 5 บาทในเกม")
        check={"number":number,"text":" / ".join(msgs) if msgs else "ไม่ถูกรางวัลในงวดนี้"}
    body='''
    <section class="hero"><div style="display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap"><div><h1>🎫 สลากออนไลน์</h1><p>ระบบสลากจำลอง ใช้เพื่อความสนุกเท่านั้น ไม่มีการรับเงินจริงหรือถอนเงินจริง</p></div><a class="btn" href="{{url_for('lottery_staff_login')}}">เจ้าหน้าที่จัดการสลาก</a></div></section>
    <div class="grid">
      <section class="card"><h2>🧾 ซื้อสลากจำลอง</h2><form method="post" class="form"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อราชทินนาม</label><input name="royal_name" required><label>เลขสลาก 3 ตัว</label><input name="ticket_no" inputmode="numeric" pattern="[0-9]{3}" maxlength="3" minlength="3" required><label>จำนวน</label><select name="quantity"><option value="1">1 ใบ</option><option value="2">2 ใบ</option></select><button class="btn primary">ยืนยันการซื้อ</button></form></section>
      <section class="card"><h2>🔎 ตรวจสอบสถานะชำระเงิน</h2><form method="get" class="form"><input name="q" value="{{request.args.get('q','')}}" placeholder="ชื่อหรือราชทินนาม"><button class="btn">ค้นหา</button></form>{% if results is not none %}<div class="list">{% for x in results %}<article class="item"><b>{{x.royal_name}}</b><div>เลข {{x.ticket_no}} • {{x.quantity}} ใบ</div><div>สถานะ: <strong>{{x.payment_status}}</strong></div></article>{% else %}<div class="empty">ไม่พบรายการ</div>{% endfor %}</div>{% endif %}</section>
    </div>
    <section class="card" style="margin-top:18px"><h2>🏆 ตรวจรางวัล</h2><form method="get" class="form"><input name="number" inputmode="numeric" maxlength="3" pattern="[0-9]{3}" placeholder="กรอกเลข 3 ตัว"><button class="btn primary">ตรวจรางวัล</button></form>{% if check %}<div class="flash success"><b>{{check.number}}</b><br>{{check.text}}</div>{% endif %}<hr><div class="grid"><div><b>รางวัลที่ 1</b> • {{draw.prize1 or 'ยังไม่ออก'}} • 20 บาทในเกม</div><div><b>รางวัลที่ 2</b> • {{draw.prize2 or 'ยังไม่ออก'}} • 15 บาทในเกม</div><div><b>รางวัลที่ 3</b> • {{draw.prize3 or 'ยังไม่ออก'}} • 10 บาทในเกม</div><div><b>เลขท้าย 2 ตัว</b> • {{draw.last2 or 'ยังไม่ออก'}} • 5 บาทในเกม</div><div><b>เลขหน้า 2 ตัว</b> • {{draw.first2 or 'ยังไม่ออก'}} • 5 บาทในเกม</div></div></section>
    '''
    return page("สลากออนไลน์",body,draw=draw,results=results if q else None,check=check)

@app.route("/admin/lottery", methods=["GET","POST"])
@admin_required
def admin_lottery():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="status":
            tid=int(request.form.get("id",0)); status=request.form.get("status")
            if status in ("รอชำระ","ชำระเงินแล้ว"):
                conn.execute("UPDATE lottery_tickets SET payment_status=?,paid_at=? WHERE id=?",(status,now() if status=="ชำระเงินแล้ว" else "",tid)); conn.commit(); flash("เปลี่ยนสถานะแล้ว", "success")
        elif action=="delete":
            conn.execute("DELETE FROM lottery_tickets WHERE id=?",(int(request.form.get("id",0)),)); conn.commit(); flash("ลบรายการแล้ว", "success")
        elif action=="draw":
            import random
            vals={k:f"{random.randint(0,999):03d}" for k in ("prize1","prize2","prize3")}; vals["last2"]=f"{random.randint(0,99):02d}"; vals["first2"]=f"{random.randint(0,99):02d}"
            conn.execute("UPDATE lottery_draws SET prize1=?,prize2=?,prize3=?,last2=?,first2=?,updated_at=? WHERE id=1",(vals["prize1"],vals["prize2"],vals["prize3"],vals["last2"],vals["first2"],now())); conn.commit(); flash("สุ่มผลรางวัลแล้ว", "success")
        conn.close(); return redirect(url_for("admin_lottery"))
    tickets=conn.execute("SELECT * FROM lottery_tickets ORDER BY id DESC").fetchall(); draw=conn.execute("SELECT * FROM lottery_draws WHERE id=1").fetchone(); conn.close()
    body='''<section class="section"><h1>🎫 ระบบสลากออนไลน์</h1><p class="muted">รายการทั้งหมดและสถานะการชำระเงินของระบบจำลอง</p><div class="card"><h2>🏆 ผลรางวัล</h2><p>รางวัล 1: {{draw.prize1 or 'ยังไม่ออก'}} • รางวัล 2: {{draw.prize2 or 'ยังไม่ออก'}} • รางวัล 3: {{draw.prize3 or 'ยังไม่ออก'}} • ท้าย: {{draw.last2 or 'ยังไม่ออก'}} • หน้า: {{draw.first2 or 'ยังไม่ออก'}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn primary" name="action" value="draw">🎲 สุ่มผลรางวัลใหม่</button></form></div><div class="list">{% for x in tickets %}<article class="item"><h3>{{x.royal_name}} • เลข {{x.ticket_no}} • {{x.quantity}} ใบ</h3><p>สถานะ: <b>{{x.payment_status}}</b> • {{x.created_at}}</p><form method="post" class="actions"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><select name="status"><option value="รอชำระ" {% if x.payment_status=='รอชำระ' %}selected{% endif %}>ยังไม่ได้ชำระเงิน</option><option value="ชำระเงินแล้ว" {% if x.payment_status=='ชำระเงินแล้ว' %}selected{% endif %}>ชำระเงินแล้ว</option></select><button class="btn good" name="action" value="status">เปลี่ยนสถานะ</button><button class="btn bad" name="action" value="delete" onclick="return confirm('ลบรายการนี้หรือไม่')">ลบ</button></form></article>{% else %}<div class="empty">ยังไม่มีรายการ</div>{% endfor %}</div></section>'''
    return page("Admin • สลากออนไลน์",body,tickets=tickets,draw=draw)

@app.route("/admin/lottery-staff", methods=["GET","POST"])
@admin_required
def admin_lottery_staff():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="add":
            username=request.form.get("username","").strip(); password=request.form.get("password","")
            if not username or not password: flash("กรุณากรอกชื่อและรหัส", "error")
            else:
                try: conn.execute("INSERT INTO lottery_staff(username,password_hash,created_at) VALUES(?,?,?)",(username,generate_password_hash(password),now())); conn.commit(); flash("เพิ่มเจ้าหน้าที่แล้ว", "success")
                except sqlite3.IntegrityError: flash("ชื่อผู้ใช้นี้มีอยู่แล้ว", "error")
        elif action=="delete": conn.execute("DELETE FROM lottery_staff WHERE id=?",(int(request.form.get("id",0)),)); conn.commit(); flash("ลบเจ้าหน้าที่แล้ว", "success")
        conn.close(); return redirect(url_for("admin_lottery_staff"))
    staff=conn.execute("SELECT * FROM lottery_staff ORDER BY id DESC").fetchall(); conn.close()
    body='''<section class="section"><h1>👤 พนักงานจัดการสลาก</h1><form method="post" class="card form"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add"><label>ชื่อ</label><input name="username" required><label>รหัส</label><input name="password" type="password" required><button class="btn primary">ตกลง</button></form><div class="list">{% for x in staff %}<article class="item"><b>{{x.username}}</b><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form></article>{% endfor %}</div></section>'''
    return page("พนักงานจัดการสลาก",body,staff=staff)

@app.route("/lottery/staff-login", methods=["GET","POST"])
def lottery_staff_login():
    if request.method=="POST":
        require_csrf(); username=request.form.get("username","").strip(); password=request.form.get("password","")
        conn=db(); row=conn.execute("SELECT * FROM lottery_staff WHERE username=?",(username,)).fetchone(); conn.close()
        if row and check_password_hash(row["password_hash"],password): session["lottery_staff_id"]=row["id"]; return redirect(url_for("lottery_staff"))
        flash("ชื่อหรือรหัสไม่ถูกต้อง", "error")
    body='''<section class="section"><div class="card form"><h1>👤 เจ้าหน้าที่จัดการสลาก</h1><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อ</label><input name="username" required><label>รหัส</label><input name="password" type="password" required><button class="btn primary">เข้าสู่ระบบ</button></form></div></section>'''
    return page("เข้าสู่ระบบเจ้าหน้าที่สลาก",body)

def lottery_staff_required(fn):
    @wraps(fn)
    def wrapper(*args,**kwargs):
        if not session.get("lottery_staff_id"): return redirect(url_for("lottery_staff_login"))
        return fn(*args,**kwargs)
    return wrapper

@app.route("/lottery/staff", methods=["GET","POST"])
@lottery_staff_required
def lottery_staff():
    conn=db()
    if request.method=="POST":
        require_csrf(); tid=int(request.form.get("id",0)); conn.execute("UPDATE lottery_tickets SET payment_status='ชำระเงินแล้ว',paid_at=? WHERE id=? AND payment_status='รอชำระ'",(now(),tid)); conn.commit(); conn.close(); return redirect(url_for("lottery_staff"))
    tickets=conn.execute("SELECT * FROM lottery_tickets WHERE payment_status='รอชำระ' ORDER BY id DESC").fetchall(); conn.close()
    body='''<section class="section"><div class="hero"><h1>👤 เจ้าหน้าที่จัดการสลาก</h1><p>แสดงเฉพาะรายการที่ยังไม่ได้รับชำระเงิน</p></div><div class="list">{% for x in tickets %}<article class="item"><h3>{{x.royal_name}}</h3><p>เลข {{x.ticket_no}} • {{x.quantity}} ใบ • {{x.created_at}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good">ยืนยันว่าชำระเงินแล้ว</button></form></article>{% else %}<div class="empty">ไม่มีรายการรอชำระ</div>{% endfor %}</div><a class="btn" href="{{url_for('lottery_home')}}">กลับหน้าสลาก</a></section>'''
    return page("เจ้าหน้าที่จัดการสลาก",body,tickets=tickets)

@app.route("/admin/laws", methods=["GET","POST"])
@admin_required
def admin_laws():
    conn=db()
    if request.method=="POST":
        require_csrf()
        action=request.form.get("action")
        if action=="add":
            title=request.form.get("title","").strip(); section=request.form.get("section","").strip()
            content=request.form.get("content","").strip(); penalty=request.form.get("penalty","").strip()
            if not title or not section or not content:
                flash("กรอกชื่อกฎหมาย มาตรา และเนื้อหาให้ครบ","error")
            else:
                conn.execute("INSERT INTO laws(sort_order,title,section,content,penalty,created_at) VALUES(?,?,?,?,?,?)",
                             (next_law_order(conn),title,section,content,penalty,now()))
                conn.commit(); flash("เพิ่มกฎหมายเรียบร้อย","success")
        elif action=="edit":
            lid=int(request.form.get("id",0)); title=request.form.get("title","").strip(); section=request.form.get("section","").strip(); content=request.form.get("content","").strip(); penalty=request.form.get("penalty","").strip()
            conn.execute("UPDATE laws SET title=?,section=?,content=?,penalty=? WHERE id=?",(title,section,content,penalty,lid)); conn.commit(); flash("แก้ไขกฎหมายแล้ว","success")
        elif action=="delete":
            lid=int(request.form.get("id",0))
            conn.execute("DELETE FROM laws WHERE id=?", (lid,)); conn.commit()
            # Re-number 1..N after deletion.
            rows=conn.execute("SELECT id FROM laws ORDER BY sort_order,id").fetchall()
            for i,row in enumerate(rows,1):
                conn.execute("UPDATE laws SET sort_order=? WHERE id=?",(i,row["id"]))
            conn.commit(); flash("ลบกฎหมายและจัดลำดับใหม่แล้ว","success")
        return redirect(url_for("admin_laws"))
    rows=conn.execute("SELECT * FROM laws ORDER BY sort_order,id").fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>📜 จัดการกฎหมายคณะสงฆ์</h1><a class="btn" href="{{url_for('admin')}}">← หลังบ้าน</a></div>
    <div class="card"><h2>เพิ่มกฎหมาย</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add">
    <label>ชื่อกฎหมาย</label><input name="title" required><label>มาตรา</label><input name="section" placeholder="เช่น มาตรา 1" required>
    <label>เนื้อหา</label><textarea name="content" required></textarea><label>โทษ/ความผิด</label><textarea name="penalty"></textarea>
    <button class="btn primary">ยืนยันเพิ่มกฎหมาย</button></form></div>
    <h2>รายการกฎหมายทั้งหมด</h2><div class="list">{% for x in rows %}<article class="item"><h3>{{x.sort_order}}. {{x.title}}</h3><p><b>{{x.section}}</b></p><p style="white-space:pre-wrap">{{x.content}}</p>{% if x.penalty %}<p><b>โทษ/ความผิด:</b> {{x.penalty}}</p>{% endif %}
    <button class="btn" type="button" onclick="document.getElementById('edit-law-{{x.id}}').style.display='block'">เปลี่ยนข้อมูล</button> <form method="post" style="display:inline" onsubmit="return confirm('ยืนยันการลบกฎหมายรายการนี้หรือไม่?');"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form><div id="edit-law-{{x.id}}" class="card" style="display:none;margin-top:8px"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="edit"><input type="hidden" name="id" value="{{x.id}}"><label>ชื่อกฎหมาย</label><input name="title" value="{{x.title}}" required><label>มาตรา</label><input name="section" value="{{x.section}}" required><label>เนื้อหา</label><textarea name="content" required>{{x.content}}</textarea><label>โทษ/ความผิด</label><textarea name="penalty">{{x.penalty}}</textarea><button class="btn primary">บันทึกการเปลี่ยนข้อมูล</button></form></div></article>{% else %}<div class="empty">ยังไม่มีรายการ</div>{% endfor %}</div></section>"""
    return page("จัดการกฎหมาย",body,rows=rows)

@app.route("/admin/temple", methods=["GET","POST"])
@admin_required
def admin_temple():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="add":
            conn.execute("INSERT INTO temples(name,ordination_date,temple,status,source,position,person_type,created_at) VALUES(?,?,?,?,?,?,?,?)",
                         (request.form["name"],request.form.get("ordination_date",""),request.form["temple"],request.form.get("status","บวชแล้ว"),"manual",request.form.get("position",""),request.form.get("person_type","พระ"),now()))
            conn.commit(); flash("เพิ่มบุคคลเข้าทะเบียนวัดแล้ว","success")
        elif action=="delete":
            conn.execute("DELETE FROM temples WHERE id=?",(request.form["id"],)); conn.commit(); flash("ลบรายการแล้ว","success")
        elif action=="edit":
            conn.execute("UPDATE temples SET name=?,ordination_date=?,temple=?,status=?,position=?,person_type=? WHERE id=?",
                         (request.form["name"],request.form.get("ordination_date",""),request.form["temple"],request.form.get("status","บวชแล้ว"),request.form.get("position",""),request.form.get("person_type","พระ"),request.form["id"]))
            conn.commit(); flash("แก้ไขข้อมูลทะเบียนวัดแล้ว","success")
        return redirect(url_for("admin_temple"))
    rows=conn.execute("SELECT * FROM temples ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🏯 จัดการทะเบียนวัด</h1><div class="card"><form class="form" method="post">
    <input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add">
    <div class="formgrid"><div><label>ประเภท</label><select name="person_type"><option value="พระ">พระ</option><option value="เณร">เณร</option></select></div><div><label>ชื่อ/ฉายา</label><input name="name" required></div><div><label>วันที่บวช</label><input name="ordination_date" type="date"></div>
    <div><label>วัดที่ประจำ</label><select name="temple" required>{% for t in temples %}<option value="{{t}}">{{t}}</option>{% endfor %}</select></div><div><label>สถานะ</label><input name="status" value="บวชแล้ว"></div></div>
    <label>ตำแหน่งทางคณะสงฆ์</label><select name="position"><option value="">-- ไม่มี/ไม่ระบุ --</option>{% for p in position_options %}<option>{{p}}</option>{% endfor %}</select>
    <button class="btn primary">เพิ่มเข้าทะเบียนวัด</button></form></div>
    <div class="tablewrap"><table><tr><th>ประเภท</th><th>ชื่อ</th><th>วันที่บวช</th><th>วัด</th><th>ตำแหน่ง</th><th>สถานะ</th><th>จัดการ</th></tr>
    {% for x in rows %}<tr><td>{{x.person_type or 'พระ'}}</td><td>{{x.name}}</td><td>{{x.ordination_date or '-'}}</td><td>{{x.temple}}</td><td>{{x.position or '-'}}</td><td>{{x.status}}</td><td><button class="btn" type="button" onclick="document.getElementById('edit-{{x.id}}').style.display='block'">เปลี่ยนข้อมูล</button>
    <form method="post" style="display:inline" onsubmit="return confirm('ยืนยันลบรายการนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form>
    <div id="edit-{{x.id}}" class="card" style="display:none;margin-top:8px"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="edit"><input type="hidden" name="id" value="{{x.id}}"><label>ประเภท</label><select name="person_type"><option value="พระ" {% if (x.person_type or 'พระ')=='พระ' %}selected{% endif %}>พระ</option><option value="เณร" {% if x.person_type=='เณร' %}selected{% endif %}>เณร</option></select><label>ชื่อ/ฉายา</label><input name="name" value="{{x.name}}" required><label>วันที่บวช</label><input name="ordination_date" type="date" value="{{x.ordination_date}}"><label>วัด</label><select name="temple" required>{% for t in temples %}<option value="{{t}}" {% if x.temple==t %}selected{% endif %}>{{t}}</option>{% endfor %}</select><label>สถานะ</label><input name="status" value="{{x.status}}"><label>ตำแหน่ง</label><select name="position"><option value="">-- ไม่ระบุ --</option>{% for p in position_options %}<option value="{{p}}" {% if x.position==p %}selected{% endif %}>{{p}}</option>{% endfor %}</select><button class="btn primary">บันทึกการเปลี่ยนข้อมูล</button></form></div></td></tr>{% endfor %}</table></div></section>"""
    return page("จัดการทะเบียนวัด",body,rows=rows,position_options=POSITION_OPTIONS)


@app.route("/admin/council", methods=["GET","POST"])
@admin_required
def admin_council():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="add":
            conn.execute("INSERT INTO council(royal_name,active_date,temple,details,position,created_at) VALUES(?,?,?,?,?,?)",
                         (request.form["royal_name"],request.form.get("active_date",""),request.form["temple"],request.form.get("details",""),request.form.get("position",""),now()))
            conn.commit(); x_setpw(request.form["royal_name"], request.form.get("pw","")); flash("เพิ่มทะเบียนมหาเถรสมาคมแล้ว","success")
        elif action=="delete":
            conn.execute("DELETE FROM x_members WHERE name=(SELECT royal_name FROM council WHERE id=?)",(request.form["id"],)); conn.execute("DELETE FROM council WHERE id=?",(request.form["id"],)); conn.commit(); flash("ลบรายการแล้ว","success")
        elif action=="edit":
            conn.execute("UPDATE council SET royal_name=?,active_date=?,temple=?,details=?,position=? WHERE id=?",
                         (request.form["royal_name"],request.form.get("active_date",""),request.form["temple"],request.form.get("details",""),request.form.get("position",""),request.form["id"]))
            conn.commit(); flash("แก้ไขทะเบียนมหาเถรสมาคมแล้ว","success")
        return redirect(url_for("admin_council"))
    rows=conn.execute("SELECT * FROM council ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🪷 จัดการทะเบียนมหาเถรสมาคม</h1><div class="card"><form class="form" method="post">
    <input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add">
    <label>รหัสเข้าระบบกรรมการ (อย่างน้อย 4 ตัว)</label><input type="password" name="pw" minlength="4" autocomplete="new-password" required>
    <label>ชื่อราชทินนาม</label><input name="royal_name" required><label>วันที่ประจำ</label><input name="active_date" type="date">
    <label>วัดที่ประจำการ</label><select name="temple" required>{% for t in temples %}<option value="{{t}}">{{t}}</option>{% endfor %}</select><label>ตำแหน่ง/หน้าที่</label><select name="position"><option value="">-- ไม่ระบุ --</option>{% for p in position_options %}<option>{{p}}</option>{% endfor %}</select><label>รายละเอียด</label><textarea name="details"></textarea><button class="btn primary">เพิ่มข้อมูล</button></form></div>
    <div class="list">{% for x in rows %}<div class="item"><h3>{{x.royal_name}}</h3><p>{{x.active_date}} • {{x.temple}} • {{x.position or '-'}}</p><p>{{x.details}}</p><button class="btn" type="button" onclick="document.getElementById('edit-council-{{x.id}}').style.display='block'">เปลี่ยนข้อมูล</button>
    <form method="post" style="display:inline" onsubmit="return confirm('ยืนยันลบรายการนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form>
    <div id="edit-council-{{x.id}}" class="card" style="display:none;margin-top:8px"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="edit"><input type="hidden" name="id" value="{{x.id}}"><label>ชื่อราชทินนาม</label><input name="royal_name" value="{{x.royal_name}}" required><label>วันที่ประจำ</label><input name="active_date" type="date" value="{{x.active_date}}"><label>วัด</label><select name="temple" required>{% for t in temples %}<option value="{{t}}" {% if x.temple==t %}selected{% endif %}>{{t}}</option>{% endfor %}</select><label>ตำแหน่ง/หน้าที่</label><select name="position"><option value="">-- ไม่ระบุ --</option>{% for p in position_options %}<option value="{{p}}" {% if x.position==p %}selected{% endif %}>{{p}}</option>{% endfor %}</select><label>รายละเอียด</label><textarea name="details">{{x.details}}</textarea><button class="btn primary">บันทึกการเปลี่ยนข้อมูล</button></form></div></div>{% endfor %}</div></section>"""
    return page("จัดการมหาเถรสมาคม",body,rows=rows,position_options=POSITION_OPTIONS)


@app.route("/admin/ordination", methods=["GET","POST"])
@admin_required
def admin_ordination():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); oid=int(request.form["id"])
        if action=="assign":
            try: pid=int(request.form["preceptor_id"])
            except (TypeError,ValueError): pid=0
            pre=conn.execute("SELECT id FROM preceptors WHERE id=?",(pid,)).fetchone()
            if not pre:
                flash("ไม่พบพระอุปัชฌาย์ที่เลือก", "error")
            else:
                cur=conn.execute("UPDATE ordination_requests SET assigned_preceptor_id=?,status='รออนุมัติจากพระอุปัชฌาย์' WHERE id=? AND status='pending'",(pid,oid))
                if not cur.rowcount:
                    flash("คำขอนี้ถูกมอบหมายหรือดำเนินการไปแล้ว", "error")
                else:
                    conn.commit(); flash("ส่งคำขอไปยังพระอุปัชฌาย์แล้ว","success")
        elif action=="reject":
            cur=conn.execute("UPDATE ordination_requests SET status='ปฏิเสธ' WHERE id=? AND status='pending'",(oid,))
            if cur.rowcount: conn.commit(); flash("ปฏิเสธคำขอแล้ว","success")
            else: flash("คำขอนี้ถูกดำเนินการไปแล้ว", "error")
        return redirect(url_for("admin_ordination"))
    rows=conn.execute("""SELECT o.*,p.username preceptor_username,p.display_name preceptor_name
                         FROM ordination_requests o LEFT JOIN preceptors p ON p.id=o.assigned_preceptor_id
                         ORDER BY o.id DESC""").fetchall()
    preceptors=conn.execute("SELECT * FROM preceptors ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🙏 จัดการคำขอบวช</h1><div class="list">
    {% for x in rows %}<article class="item"><h3>{{x.real_name}} • {{x.kind}}</h3><p>อายุ {{x.age}} • สังกัด {{x.temple}} • ท่องบทสวด: {{x.chant}}</p><p>วัดเกิด: {{x.birth_temple}}</p><p>เหตุผล: {{x.reason}}</p><p>สถานะ: <span class="badge">{{x.status}}</span></p>
    {% if x.status=='pending' %}
    <form class="form" method="post" onsubmit="return confirm('ยืนยันส่งคำขอนี้ให้พระอุปัชฌาย์ที่เลือก?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="action" value="assign">
    <label>เลือกพระอุปัชฌาย์</label><select name="preceptor_id" required><option value="">-- เลือก --</option>{% for p in preceptors %}<option value="{{p.id}}">{{p.display_name or p.username}} ({{p.username}})</option>{% endfor %}</select><button class="btn primary">ส่งให้พระอุปัชฌาย์</button></form>
    {% endif %}{% if x.status=='pending' %}<form method="post" style="margin-top:8px" onsubmit="return confirm('ยืนยันปฏิเสธคำขอบวชนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="action" value="reject"><button class="btn bad">ปฏิเสธ</button></form>{% endif %}
    </article>{% else %}<div class="empty">ไม่มีคำขอ</div>{% endfor %}</div></section>"""
    return page("คำขอบวช",body,rows=rows,preceptors=preceptors)

@app.route("/admin/employees", methods=["GET","POST"])
@admin_required
def admin_employees():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="create":
            username=request.form["username"].strip(); password=request.form["password"]; display=request.form.get("display_name","").strip()
            try:
                conn.execute("INSERT INTO employees(username,password_hash,display_name,created_at,position) VALUES(?,?,?,?,?)",
                             (username,generate_password_hash(password),display,now(),request.form.get("position","")))
                conn.commit(); flash("เพิ่มบัญชีพนักงานแล้ว","success")
            except sqlite3.IntegrityError: flash("ชื่อผู้ใช้นี้มีอยู่แล้ว","error")
        elif action=="delete":
            conn.execute("DELETE FROM employees WHERE id=?",(request.form["id"],)); conn.commit(); flash("ลบบัญชีพนักงานแล้ว","success")
        elif action=="edit":
            conn.execute("UPDATE employees SET username=?,display_name=?,position=? WHERE id=?",
                         (request.form["username"].strip(),request.form.get("display_name","").strip(),request.form.get("position",""),request.form["id"]))
            if request.form.get("password"):
                conn.execute("UPDATE employees SET password_hash=? WHERE id=?",(generate_password_hash(request.form["password"]),request.form["id"]))
            conn.commit(); flash("แก้ไขข้อมูลพนักงานแล้ว","success")
        return redirect(url_for("admin_employees"))
    rows=conn.execute("SELECT id,username,display_name,total_works,position,created_at FROM employees ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>👨‍💼 ระบบพนักงาน</h1><div class="card"><form class="form" method="post">
    <input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="create"><div class="formgrid"><div><label>ชื่อผู้ใช้</label><input name="username" required></div>
    <div><label>รหัสผู้ใช้</label><input name="password" type="password" required></div><div><label>ชื่อ</label><input name="display_name"></div></div><label>ตำแหน่งทางคณะสงฆ์</label><select name="position"><option value="">-- ไม่ระบุ --</option>{% for p in position_options %}<option>{{p}}</option>{% endfor %}</select><button class="btn primary">เพิ่มบัญชีพนักงาน</button></form></div>
    <div class="tablewrap"><table><tr><th>ชื่อผู้ใช้</th><th>ชื่อ</th><th>ตำแหน่ง</th><th>ผลงานสะสม</th><th>จัดการ</th></tr>{% for x in rows %}<tr><td>{{x.username}}</td><td>{{x.display_name}}</td><td>{{x.position or '-'}}</td><td>{{x.total_works}}</td><td><button class="btn" type="button" onclick="document.getElementById('edit-emp-{{x.id}}').style.display='block'">เปลี่ยนข้อมูล</button><form method="post" style="display:inline" onsubmit="return confirm('ยืนยันลบบัญชีพนักงานนี้? ข้อมูลผลงาน/ใบสมัครที่ผูกกับบัญชีอาจถูกลบด้วย')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form>
    <div id="edit-emp-{{x.id}}" class="card" style="display:none;margin-top:8px"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="edit"><input type="hidden" name="id" value="{{x.id}}"><label>ชื่อผู้ใช้</label><input name="username" value="{{x.username}}" required><label>ชื่อ</label><input name="display_name" value="{{x.display_name}}"><label>รหัสใหม่ (เว้นว่างถ้าไม่เปลี่ยน)</label><input name="password" type="password"><label>ตำแหน่ง</label><select name="position"><option value="">-- ไม่ระบุ --</option>{% for p in position_options %}<option value="{{p}}" {% if x.position==p %}selected{% endif %}>{{p}}</option>{% endfor %}</select><button class="btn primary">บันทึกการเปลี่ยนข้อมูล</button></form></div></td></tr>{% endfor %}</table></div></section>"""
    return page("ระบบพนักงาน",body,rows=rows,position_options=POSITION_OPTIONS)
@app.route("/admin/works", methods=["GET","POST"])
@admin_required
def admin_works():
    conn=db()
    if request.method=="POST":
        require_csrf(); wid=int(request.form["id"]); action=request.form["action"]
        row=conn.execute("SELECT * FROM works WHERE id=?",(wid,)).fetchone()
        if row and row["status"]=="pending" and action in ("approve","reject"):
            status="approved" if action=="approve" else "rejected"
            cur=conn.execute("UPDATE works SET status=? WHERE id=? AND status='pending'",(status,wid))
            if cur.rowcount:
                if status=="approved":
                    conn.execute("UPDATE employees SET total_works=total_works+? WHERE id=?",(row["work_count"],row["employee_id"]))
                conn.commit(); flash("อนุมัติ/ปฏิเสธผลงานเรียบร้อยแล้ว","success")
            else:
                flash("รายการนี้ถูกดำเนินการไปแล้ว","error")
        return redirect(url_for("admin_works"))
    rows=conn.execute("""SELECT w.*,e.username,e.display_name FROM works w JOIN employees e ON e.id=w.employee_id ORDER BY w.id DESC""").fetchall(); conn.close()
    body="""<section class="section"><h1>🏆 อนุมัติผลงาน</h1><div class="list">{% for x in rows %}<article class="item"><h3>{{x.name}} • {{x.work_count}} ผลงาน</h3>
    <p>พนักงาน: {{x.display_name or x.username}} • <span class="badge">{{x.status}}</span></p>{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}
    {% if x.status=='pending' %}<div class="actions"><form method="post" onsubmit="return confirm('ยืนยันอนุมัติผลงานรายการนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="action" value="approve"><button class="btn good">อนุมัติ</button></form>
    <form method="post" onsubmit="return confirm('ยืนยันปฏิเสธผลงานรายการนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="action" value="reject"><button class="btn bad">ปฏิเสธ</button></form></div>{% endif %}</article>{% else %}<div class="empty">ไม่มีรายการ</div>{% endfor %}</div></section>"""
    return page("อนุมัติผลงาน",body,rows=rows)

@app.route("/admin/study",methods=["GET","POST"])
@admin_required
def admin_study():
    conn=db()
    if request.method=="POST":
        require_csrf(); sid=int(request.form.get("id",0)); action=request.form.get("action"); row=conn.execute("SELECT * FROM study_applications WHERE id=?",(sid,)).fetchone()
        if row:
            if action=="pass":
                temple=request.form.get("temple","")
                if temple not in TEMPLE_OPTIONS: flash("กรุณาเลือกวัด","error")
                else:
                    conn.execute("UPDATE study_applications SET status='approved',exam_result='ผ่าน',temple=? WHERE id=?",(temple,sid))
                    label=row["type"]+" "+row["level"]
                    if not conn.execute("SELECT id FROM temples WHERE source='study_exam' AND source_ref=?",(str(sid),)).fetchone():
                        conn.execute("INSERT INTO temples(name,ordination_date,temple,status,source,source_ref,position,created_at) VALUES(?,?,?,?,?,?,?,?)",(row["name"],"",temple,label,"study_exam",str(sid),"",now()))
                    conn.commit(); flash("บันทึกว่าสอบผ่านและเพิ่มสถานะในทะเบียนวัดแล้ว","success")
            elif action=="fail" or action=="delete": conn.execute("DELETE FROM study_applications WHERE id=?",(sid,)); conn.commit(); flash("ลบใบสมัคร/ผลสอบไม่ผ่านแล้ว","success")
        conn.close(); return redirect(url_for("admin_study"))
    rows=conn.execute("SELECT s.*,e.username,e.display_name FROM study_applications s LEFT JOIN employees e ON e.id=s.employee_id ORDER BY s.id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>📚 ใบสมัครนักธรรม/เปรียญธรรม</h1><div class="list">{% for x in rows %}<article class="item"><h3>{{x.name}} • {{x.type}} {{x.level}}</h3><p>พรรษา {{x.vassa}} • วัด {{x.temple or 'ยังไม่ระบุ'}} • <span class="badge">{{x.status}} {{x.exam_result}}</span></p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><select name="temple"><option value="">เลือกวัดเมื่อสอบผ่าน</option>{% for t in temples %}<option value="{{t}}" {% if x.temple==t %}selected{% endif %}>{{t}}</option>{% endfor %}</select><button class="btn good" name="action" value="pass">สอบผ่าน</button><button class="btn bad" name="action" value="fail">ไม่ผ่าน/ลบ</button><button class="btn" name="action" value="delete">ลบประวัติ</button></form></article>{% else %}<div class="empty">ยังไม่มีใบสมัคร</div>{% endfor %}</div></section>"""
    return page("ใบสมัครนักธรรม/เปรียญธรรม", body, rows=rows, temples=TEMPLE_OPTIONS)

@app.route("/admin/preceptor", methods=["GET","POST"])
@admin_required
def admin_preceptor():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="create":
            try:
                conn.execute("INSERT INTO preceptors(username,password_hash,display_name,created_at,position) VALUES(?,?,?,?,?)",
                             (request.form["username"],generate_password_hash(request.form["password"]),request.form.get("display_name",""),now(),request.form.get("position","พระอุปัชฌาย์")))
                conn.commit(); flash("สร้างบัญชีพระอุปัชฌาย์แล้ว","success")
            except sqlite3.IntegrityError: flash("ชื่อผู้ใช้นี้มีอยู่แล้ว","error")
        elif action=="delete":
            conn.execute("DELETE FROM preceptors WHERE id=?",(request.form["id"],)); conn.commit(); flash("ลบบัญชีพระอุปัชฌาย์แล้ว","success")
        elif action=="edit":
            conn.execute("UPDATE preceptors SET username=?,display_name=?,position=? WHERE id=?",
                         (request.form["username"],request.form.get("display_name",""),request.form.get("position",""),request.form["id"]))
            if request.form.get("password"):
                conn.execute("UPDATE preceptors SET password_hash=? WHERE id=?",(generate_password_hash(request.form["password"]),request.form["id"]))
            conn.commit(); flash("แก้ไขข้อมูลพระอุปัชฌาย์แล้ว","success")
        elif action in ("approve","reject"):
            pid=int(request.form["id"]); row=conn.execute("SELECT * FROM preceptor_applications WHERE id=? AND status='pending'",(pid,)).fetchone()
            if row:
                status="approved" if action=="approve" else "rejected"; conn.execute("UPDATE preceptor_applications SET status=? WHERE id=?",(status,pid))
                if status=="approved" and not conn.execute("SELECT id FROM temples WHERE source='preceptor_application' AND source_ref=?",(str(row["id"]),)).fetchone():
                    conn.execute("INSERT INTO temples(name,ordination_date,temple,status,source,source_ref,position,created_at) VALUES(?,?,?,?,?,?,?,?)",
                                 (row["name"],"",row["temple"],"รอสอบอุปัชฌาย์","preceptor_application",str(row["id"]),"พระอุปัชฌาย์",now()))
                conn.commit(); flash("ดำเนินการสมัครอุปัชฌาย์แล้ว","success")
            else: flash("คำขอนี้ถูกดำเนินการไปแล้วหรือไม่พบข้อมูล","error")
        return redirect(url_for("admin_preceptor"))
    preceptors=conn.execute("SELECT * FROM preceptors ORDER BY id DESC").fetchall()
    apps=conn.execute("SELECT a.*,e.username FROM preceptor_applications a LEFT JOIN employees e ON e.id=a.employee_id ORDER BY a.id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🧘 ระบบพระอุปัชฌาย์</h1><div class="card"><h2>เพิ่มบัญชีพระอุปัชฌาย์</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="create"><div class="formgrid"><div><label>ชื่อผู้ใช้</label><input name="username" required></div><div><label>รหัสผู้ใช้</label><input name="password" type="password" required></div><div><label>ชื่อ</label><input name="display_name"></div></div><label>ตำแหน่งทางคณะสงฆ์</label><select name="position">{% for p in position_options %}<option {% if p=='พระอุปัชฌาย์' %}selected{% endif %}>{{p}}</option>{% endfor %}</select><button class="btn primary">สร้างบัญชี</button></form></div>
    <h2>คำขอสมัครอุปัชฌาย์</h2><div class="list">{% for x in apps %}<div class="item"><h3>{{x.name}}</h3><p>พรรษา {{x.vassa}} • {{x.temple}} • <span class="badge">{{x.status}}</span></p>{% if x.status=='pending' %}<div class="actions"><form method="post" onsubmit="return confirm('ยืนยันการดำเนินการกับคำขอนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="approve">อนุมัติ</button><button class="btn bad" name="action" value="reject">ปฏิเสธ</button></form></div>{% endif %}</div>{% else %}<div class="empty">ไม่มีคำขอ</div>{% endfor %}</div>
    <h2>บัญชีพระอุปัชฌาย์</h2><div class="tablewrap"><table><tr><th>ผู้ใช้</th><th>ชื่อ</th><th>ตำแหน่ง</th><th>จัดการ</th></tr>{% for x in preceptors %}<tr><td>{{x.username}}</td><td>{{x.display_name}}</td><td>{{x.position or '-'}}</td><td><button class="btn" type="button" onclick="document.getElementById('edit-pre-{{x.id}}').style.display='block'">เปลี่ยนข้อมูล</button><form method="post" style="display:inline" onsubmit="return confirm('ยืนยันลบบัญชีนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form><div id="edit-pre-{{x.id}}" class="card" style="display:none;margin-top:8px"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="edit"><input type="hidden" name="id" value="{{x.id}}"><label>ชื่อผู้ใช้</label><input name="username" value="{{x.username}}" required><label>ชื่อ</label><input name="display_name" value="{{x.display_name}}"><label>รหัสใหม่ (เว้นว่างถ้าไม่เปลี่ยน)</label><input name="password" type="password"><label>ตำแหน่ง</label><select name="position"><option value="">-- ไม่ระบุ --</option>{% for p in position_options %}<option value="{{p}}" {% if x.position==p %}selected{% endif %}>{{p}}</option>{% endfor %}</select><button class="btn primary">บันทึกการเปลี่ยนข้อมูล</button></form></div></td></tr>{% endfor %}</table></div></section>"""
    return page("ระบบพระอุปัชฌาย์",body,preceptors=preceptors,apps=apps,position_options=POSITION_OPTIONS)
@app.route("/admin/prayers", methods=["GET","POST"])
@admin_required
def admin_prayers():
    conn=db()
    if request.method=="POST":
        require_csrf()
        if request.form.get("action")=="delete":
            conn.execute("DELETE FROM prayers WHERE id=?",(request.form["id"],)); conn.commit(); flash("ลบบทสวดแล้ว","success")
        elif request.form.get("action")=="edit":
            img=save_upload(request.files.get("image"),"prayer")
            if img:
                conn.execute("UPDATE prayers SET title=?,link=?,image_file=?,body=? WHERE id=?",(request.form["title"],request.form.get("link",""),img,request.form.get("body",""),request.form["id"]))
            else:
                conn.execute("UPDATE prayers SET title=?,link=?,body=? WHERE id=?",(request.form["title"],request.form.get("link",""),request.form.get("body",""),request.form["id"]))
            conn.commit(); flash("แก้ไขบทสวดแล้ว","success")
        else:
            img=save_upload(request.files.get("image"),"prayer")
            conn.execute("INSERT INTO prayers(title,link,image_file,body,created_at) VALUES(?,?,?,?,?)",
                         (request.form["title"],request.form.get("link",""),img,request.form.get("body",""),now()))
            conn.commit(); flash("เพิ่มบทสวดแล้ว","success")
        return redirect(url_for("admin_prayers"))
    rows=conn.execute("SELECT * FROM prayers ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>📖 จัดการบทสวดมนต์</h1><div class="card"><form class="form" method="post" enctype="multipart/form-data">
    <input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อบทสวด/หนังสือ</label><input name="title" required><label>ลิงก์</label><input name="link" type="url" placeholder="https://..."><label>รูปภาพ</label><input name="image" type="file" accept="image/*"><label>ข้อความบทสวด</label><textarea name="body"></textarea><button class="btn primary">เพิ่มบทสวด</button></form></div>
    <div class="list">{% for x in rows %}<div class="item"><h3>{{x.title}}</h3>{% if x.link %}<p>{{x.link}}</p>{% endif %}{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<button class="btn" type="button" onclick="document.getElementById('edit-prayer-{{x.id}}').style.display='block'">เปลี่ยนข้อมูล</button> <form method="post" style="display:inline" onsubmit="return confirm('ยืนยันลบบทสวดนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form><div id="edit-prayer-{{x.id}}" class="card" style="display:none;margin-top:8px"><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="edit"><input type="hidden" name="id" value="{{x.id}}"><label>ชื่อบทสวด/หนังสือ</label><input name="title" value="{{x.title}}" required><label>ลิงก์</label><input name="link" type="url" value="{{x.link}}"><label>รูปใหม่ (ถ้าต้องการเปลี่ยน)</label><input name="image" type="file" accept="image/*"><label>ข้อความบทสวด</label><textarea name="body">{{x.body}}</textarea><button class="btn primary">บันทึกการเปลี่ยนข้อมูล</button></form></div></div>{% endfor %}</div></section>"""
    return page("จัดการบทสวด",body,rows=rows)

@app.route("/admin/salary", methods=["GET","POST"])
@admin_required
def admin_salary():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="toggle":
            openv=int(request.form["value"]); conn.execute("UPDATE salary_settings SET is_open=? WHERE id=1",(openv,)); conn.commit()
            flash("เปลี่ยนสถานะการรับคำขอเงินเดือนแล้ว","success")
        elif action in ("approve","reject"):
            rid=int(request.form["id"]); status="approved" if action=="approve" else "rejected"
            cur=conn.execute("UPDATE salary_requests SET status=? WHERE id=? AND status='pending'",(status,rid))
            if cur.rowcount:
                conn.commit(); flash("ดำเนินการคำขอเงินเดือนแล้ว","success")
            else:
                flash("คำขอนี้ถูกดำเนินการไปแล้ว","error")
        elif action=="delete":
            cur=conn.execute("DELETE FROM salary_requests WHERE id=? AND status='approved'",(request.form["id"],))
            if cur.rowcount:
                conn.commit(); flash("ลบรายการหลังยืนยันว่าจ่ายเงินแล้ว","success")
            else:
                flash("ลบได้เฉพาะรายการที่อนุมัติแล้ว","error")
        return redirect(url_for("admin_salary"))
    setting=conn.execute("SELECT is_open FROM salary_settings WHERE id=1").fetchone()
    rows=conn.execute("SELECT s.*,e.username,e.display_name FROM salary_requests s JOIN employees e ON e.id=s.employee_id ORDER BY s.id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>💰 ระบบเงินเดือน</h1><div class="card"><h2>รับคำขอเงินเดือน: <span class="badge {{'good' if setting.is_open else 'bad'}}">{{'เปิดรับ' if setting.is_open else 'ปิดรับ'}}</span></h2>
    <div class="actions"><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="value" value="1"><button class="btn good">เปิดรับเงินเดือน</button></form>
    <form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="value" value="0"><button class="btn bad">ปิดรับเงินเดือน</button></form></div></div>
    <h2>คำขอเงินเดือน</h2><div class="list">{% for x in rows %}<article class="item"><h3>{{x.name}} • {{x.total_works}} ผลงาน</h3><p>วัด: {{x.temple}} • ช่องทาง: {{x.payment_channel}}</p><p>สถานะ: <span class="badge">{{x.status}}</span></p>
    {% if x.status=='pending' %}<form method="post" onsubmit="return confirm('ยืนยันการดำเนินการกับคำขอเงินเดือนนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="approve">อนุมัติ</button><button class="btn bad" name="action" value="reject">ปฏิเสธ</button></form>{% elif x.status=='approved' %}<p><b>ช่องทางรับเงิน:</b> {{x.payment_channel}}</p><form method="post" onsubmit="return confirm('ยืนยันว่าจ่ายเงินแล้วและต้องการลบรายการนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn warn" name="action" value="delete">ลบหลังจ่ายเงิน</button></form>{% endif %}</article>{% else %}<div class="empty">ไม่มีคำขอ</div>{% endfor %}</div></section>"""
    return page("ระบบเงินเดือน",body,setting=setting,rows=rows)

# ------------------------- Employee -------------------------

@app.route("/employee/login", methods=["GET","POST"])
def employee_login():
    if request.method=="POST":
        require_csrf(); conn=db()
        row=conn.execute("SELECT * FROM employees WHERE username=?",(request.form["username"],)).fetchone(); conn.close()
        if row and check_password_hash(row["password_hash"],request.form["password"]):
            banned=security_status("employee",row["id"])
            if banned: return white_ban_page(banned)
            session.clear(); session["role"]="employee"; session["user_id"]=row["id"]; session["csrf"]=secrets.token_urlsafe(24)
            return redirect(url_for("employee"))
        flash("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง","error")
    body="""<section class="login"><div class="card"><h1>👨‍💼 ระบบพนักงาน</h1><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}">
    <label>ชื่อ</label><input name="username" required><label>รหัส</label><input name="password" type="password" required><button class="btn primary">เข้าสู่ระบบ</button></form></div></section>"""
    return page("เข้าสู่ระบบพนักงาน",body)

@app.route("/employee", methods=["GET","POST"])
@employee_required
def employee():
    emp=current_employee()
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form["action"]
        if action=="work":
            name=request.form.get("name","").strip()
            try: count=int(request.form.get("work_count","0"))
            except (TypeError,ValueError): count=0
            if not name or count < 1 or count > 100000:
                flash("กรอกชื่อผลงานและจำนวนผลงานให้ถูกต้อง (1-100000)","error")
            else:
                img=save_upload(request.files.get("image"),"work")
                conn.execute("INSERT INTO works(employee_id,name,work_count,image_file,created_at) VALUES(?,?,?,?,?)",
                             (emp["id"],name,count,img,now())); conn.commit(); flash("ส่งผลงานรออนุมัติแล้ว","success")
        elif action=="delete_work":
            wid=int(request.form.get("id",0)); cur=conn.execute("DELETE FROM works WHERE id=? AND employee_id=?",(wid,emp["id"]))
            if cur.rowcount:
                conn.commit()
                if delete_action_security("employee",emp["id"]): return white_ban_page(datetime.now()+timedelta(hours=1))
                flash("ลบประวัติผลงานแล้ว","success")
        elif action=="study":
            name=request.form.get("name","").strip(); typ=request.form.get("type","").strip(); vassa=request.form.get("vassa","").strip(); level=request.form.get("level","").strip()
            if not name or typ not in ("นักธรรม","เปรียญธรรม") or not vassa or not level:
                flash("กรอกข้อมูลสมัครเรียนให้ครบและถูกต้อง","error")
            else:
                dup=conn.execute("SELECT id FROM study_applications WHERE employee_id=? AND name=? AND type=? AND level=? AND status='pending'",(emp["id"],name,typ,level)).fetchone()
                if dup: flash("มีใบสมัครรายการเดียวกันที่กำลังรออนุมัติอยู่แล้ว","error")
                else:
                    conn.execute("INSERT INTO study_applications(employee_id,name,type,vassa,level,created_at) VALUES(?,?,?,?,?,?)",
                                 (emp["id"],name,typ,vassa,level,now())); conn.commit(); flash("ส่งสมัครเรียนแล้ว","success")
        elif action=="study_approve" or action=="study_reject":
            sid=int(request.form["study_id"])
            row=conn.execute("SELECT * FROM study_applications WHERE id=? AND status='pending' AND (employee_id IS NULL OR employee_id != ?)",(sid,emp['id'])).fetchone()
            if not row:
                flash("ใบสมัครนี้ถูกดำเนินการไปแล้วหรือไม่พบข้อมูล", "error")
            elif action=="study_reject":
                cur=conn.execute("DELETE FROM study_applications WHERE id=? AND status='pending'",(sid,))
                if cur.rowcount:
                    conn.commit(); flash("ปฏิเสธใบสมัครเรียนแล้ว","success")
            else:
                temple=request.form.get("temple","").strip()
                if not temple:
                    flash("ต้องระบุวัดก่อนอนุมัติใบสมัคร", "error")
                else:
                    cur=conn.execute("UPDATE study_applications SET status='approved',employee_id=COALESCE(employee_id,?),temple=? WHERE id=? AND status='pending'",(emp["id"],temple,sid))
                    if cur.rowcount:
                        conn.commit(); flash("อนุมัติใบสมัครเรียนแล้ว รอ Admin บันทึกผลสอบ","success")
                    else:
                        flash("ใบสมัครนี้ถูกดำเนินการไปแล้ว", "error")
        elif action=="preceptor_apply":
            name=request.form.get("name","").strip(); vassa=request.form.get("vassa","").strip(); temple=request.form.get("temple","").strip()
            if not name or not vassa or not temple:
                flash("กรอกข้อมูลสมัครอุปัชฌาย์ให้ครบ","error")
            else:
                dup=conn.execute("SELECT id FROM preceptor_applications WHERE employee_id=? AND status='pending'",(emp["id"],)).fetchone()
                if dup: flash("มีคำขอสมัครอุปัชฌาย์ที่กำลังรออนุมัติอยู่แล้ว","error")
                else:
                    conn.execute("INSERT INTO preceptor_applications(employee_id,name,vassa,temple,created_at) VALUES(?,?,?,?,?)",
                                 (emp["id"],name,vassa,temple,now())); conn.commit(); flash("ส่งสมัครอุปัชฌาย์แล้ว","success")
        elif action=="promotion":
            fields=[request.form.get(k,"").strip() for k in ("royal_name","vassa","temple","position","current_rank","requested_rank","temple_role")]
            royal_name,vassa,temple,position,current_rank,requested_rank,temple_role=fields
            if not all(fields): flash("กรอกข้อมูลขอเลื่อนสมณศักดิ์ให้ครบ","error")
            else:
                dup=conn.execute("SELECT id FROM promotion_requests WHERE employee_id=? AND status='pending'",(emp["id"],)).fetchone()
                if dup: flash("มีคำขอเลื่อนสมณศักดิ์ที่กำลังรออนุมัติอยู่แล้ว","error")
                else:
                    conn.execute("INSERT INTO promotion_requests(employee_id,applicant_name,royal_name,vassa,temple,position,current_rank,requested_rank,temple_role,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(emp["id"],emp["display_name"] or emp["username"],royal_name,vassa,temple,position,current_rank,requested_rank,temple_role,now()))
                    conn.commit(); flash("ส่งคำขอเลื่อนสมณศักดิ์แล้ว","success")
        elif action=="salary":
            setting=conn.execute("SELECT is_open FROM salary_settings WHERE id=1").fetchone()
            if not setting["is_open"]:
                flash("ขณะนี้ปิดรับคำขอเงินเดือน","error")
            else:
                name=request.form.get("name","").strip(); temple=request.form.get("temple","").strip(); channel=request.form.get("payment_channel","").strip()
                try: total_works=int(request.form.get("total_works","0"))
                except (TypeError,ValueError): total_works=-1
                if not name or not temple or not channel or total_works < 0:
                    flash("กรอกข้อมูลเงินเดือนให้ครบและถูกต้อง","error")
                else:
                    dup=conn.execute("SELECT id FROM salary_requests WHERE employee_id=? AND status='pending'",(emp["id"],)).fetchone()
                    if dup: flash("มีคำขอเงินเดือนที่กำลังรออนุมัติอยู่แล้ว","error")
                    else:
                        conn.execute("INSERT INTO salary_requests(employee_id,name,temple,total_works,payment_channel,created_at) VALUES(?,?,?,?,?,?)",
                                     (emp["id"],name,temple,total_works,channel,now()))
                        conn.commit(); flash("ส่งคำขอเงินเดือนแล้ว","success")
        return redirect(url_for("employee"))
    works=conn.execute("SELECT * FROM works WHERE employee_id=? ORDER BY id DESC",(emp["id"],)).fetchall()
    study=conn.execute("SELECT * FROM study_applications WHERE employee_id=? OR employee_id IS NULL ORDER BY id DESC",(emp["id"],)).fetchall()
    pending_public_study=conn.execute("SELECT * FROM study_applications WHERE status='pending' AND (employee_id IS NULL OR employee_id != ?) ORDER BY id DESC",(emp['id'],)).fetchall()
    preapps=conn.execute("SELECT * FROM preceptor_applications WHERE employee_id=? ORDER BY id DESC",(emp["id"],)).fetchall()
    setting=conn.execute("SELECT is_open FROM salary_settings WHERE id=1").fetchone()
    salary=conn.execute("SELECT * FROM salary_requests WHERE employee_id=? ORDER BY id DESC",(emp["id"],)).fetchall()
    promotions=conn.execute("SELECT * FROM promotion_history WHERE employee_id=? ORDER BY id DESC",(emp["id"],)).fetchall()
    promotion_status=conn.execute("SELECT * FROM promotion_requests WHERE employee_id=? ORDER BY id DESC",(emp["id"],)).fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><div><h1>👨‍💼 {{emp.display_name or emp.username}}</h1><p class="muted">ผลงานสะสม <b>{{emp.total_works}}</b> รายการ</p></div></div>
    <div class="grid">
    <div class="card"><h2>🏆 ลงผลงาน</h2><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="work">
    <label>ชื่อผลงาน/ชื่อ</label><input name="name" required><label>จำนวนผลงาน</label><input name="work_count" type="number" min="1" required><label>รูปภาพผลงาน</label><input name="image" type="file" accept="image/*"><button class="btn primary">ส่งผลงาน</button></form></div>
    <div class="card"><h2>📚 สมัครนักธรรม/เปรียญธรรม</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="study">
    <label>ชื่อ</label><input name="name" required><label>ประเภท</label><select name="type"><option>นักธรรม</option><option>เปรียญธรรม</option></select><label>พรรษา</label><input name="vassa" required><label>ชั้น</label><input name="level" required><button class="btn primary">ส่งสมัคร</button></form></div>
    <div class="card"><h2>📚 อนุมัติใบสมัครเรียน</h2><p class="muted">ใบสมัครที่ส่งจากหน้าแรกจะมารอที่นี่</p>
    {% for x in pending_public_study %}<form class="form" method="post" style="border-top:1px solid var(--line);padding-top:10px;margin-top:10px"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="study_id" value="{{x.id}}"><select name="temple" required><option value="">-- เลือกวัด --</option>{% for t in temples %}<option value="{{t}}">{{t}}</option>{% endfor %}</select><b>{{x.name}} • {{x.type}} {{x.level}} • พรรษา {{x.vassa}}</b><div class="actions"><button class="btn good" name="action" value="study_approve" onclick="return confirm('ยืนยันอนุมัติใบสมัครเรียนนี้?')">อนุมัติ</button><button class="btn bad" name="action" value="study_reject" onclick="return confirm('ยืนยันปฏิเสธใบสมัครเรียนนี้?')">ปฏิเสธ</button></div></form>{% else %}<p>ไม่มีใบสมัครรออนุมัติ</p>{% endfor %}</div>
    <div class="card"><h2>🧘 สมัครอุปัชฌาย์</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="preceptor_apply">
    <label>ชื่อ</label><input name="name" required><label>พรรษา</label><input name="vassa" required><label>สังกัดวัด</label><select name="temple" required>{% for t in temples %}<option value="{{t}}">{{t}}</option>{% endfor %}</select><button class="btn primary">ส่งสมัคร</button></form></div>
    <div class="card"><h2>🎖️ ยื่นเลื่อนสมณศักดิ์</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="promotion">
    <label>ชื่อราชทินนาม</label><input name="royal_name" required><label>พรรษา</label><input name="vassa" required><label>สังกัดวัด</label><select name="temple" required>{% for t in temples %}<option value="{{t}}">{{t}}</option>{% endfor %}</select><label>ตำแหน่ง</label><select name="position">{% for p in position_options %}<option>{{p}}</option>{% endfor %}</select><label>ชั้นยศปัจจุบัน</label><input name="current_rank" required><label>ชั้นยศที่จะขอเลื่อน</label><input name="requested_rank" required><label>ตำแหน่งอะไรในวัดของตัวเอง</label><input name="temple_role" required><button class="btn primary">ยื่นคำขอ</button></form></div>
    <div class="card"><h2>🙏 กิจนิมนต์</h2><a class="btn primary" href="{{url_for('temple_invitations')}}">ดูคำขอกิจนิมนต์</a><a class="btn" href="{{url_for('temple_death')}}">🕯️ บันทึกมรณภาพ</a></div>
    <div class="card"><h2>💰 เบิกเงินเดือน</h2>{% if setting.is_open %}<form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="salary">
    <label>ชื่อ</label><input name="name" required><label>สังกัดวัด</label><select name="temple" required>{% for t in temples %}<option value="{{t}}">{{t}}</option>{% endfor %}</select><label>ผลงานทั้งหมด</label><input name="total_works" type="number" min="0" value="{{emp.total_works}}" required><label>ช่องทางรับเงิน</label><input name="payment_channel" placeholder="เช่น พร้อมเพย์/บัญชี..." required><button class="btn primary">ส่งคำขอเงินเดือน</button></form>{% else %}<p>ผู้ดูแลยังไม่เปิดรับคำขอเงินเดือน</p>{% endif %}</div></div>
    <h2>ประวัติผลงาน</h2><div class="list">{% for x in works %}<div class="item">{{x.name}} • {{x.work_count}} • <span class="badge">{{x.status}}</span>{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<form method="post" style="margin-top:8px" onsubmit="return confirm('ลบประวัติผลงานนี้หรือไม่? การลบครั้งที่ 2 จะถูกระงับบัญชี 1 ชั่วโมง')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete_work"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form></div>{% endfor %}</div>
    <h2>ประวัติขอเลื่อนสมณศักดิ์</h2><div class="list">{% for x in promotion_status %}<div class="item">{{x.royal_name}} • {{x.current_rank}} → {{x.requested_rank}} • <span class="badge">{{x.status}}</span></div>{% else %}<div class="empty">ยังไม่มี</div>{% endfor %}</div>
    <h2>ประวัติที่อนุมัติแล้ว</h2><div class="list">{% for x in promotions %}<div class="item">{{x.royal_name}} • {{x.requested_rank}} • <span class="badge">อนุมัติแล้ว</span></div>{% else %}<div class="empty">ยังไม่มี</div>{% endfor %}</div>
    <h2>สถานะสมัครเรียน</h2><div class="list">{% for x in study %}<div class="item">{{x.type}} {{x.level}} • <span class="badge">{{x.status}}</span></div>{% else %}<div class="empty">ยังไม่มี</div>{% endfor %}</div>
    <h2>สถานะสมัครอุปัชฌาย์</h2><div class="list">{% for x in preapps %}<div class="item">{{x.name}} • <span class="badge">{{x.status}}</span></div>{% else %}<div class="empty">ยังไม่มี</div>{% endfor %}</div>
    <h2>สถานะเงินเดือน</h2><div class="list">{% for x in salary %}<div class="item">{{x.total_works}} ผลงาน • <span class="badge">{{x.status}}</span>{% if x.status=='approved' %}<p><b>ช่องทางรับเงิน:</b> {{x.payment_channel}}</p>{% endif %}</div>{% else %}<div class="empty">ยังไม่มี</div>{% endfor %}</div>
    </section>"""
    return page("ระบบพนักงาน",body,emp=emp,works=works,study=study,pending_public_study=pending_public_study,preapps=preapps,setting=setting,salary=salary,promotions=promotions,promotion_status=promotion_status,position_options=POSITION_OPTIONS)

# ------------------------- Preceptor -------------------------

@app.route("/preceptor/login", methods=["GET","POST"])
def preceptor_login():
    if request.method=="POST":
        require_csrf(); conn=db()
        row=conn.execute("SELECT * FROM preceptors WHERE username=?",(request.form["username"],)).fetchone(); conn.close()
        if row and check_password_hash(row["password_hash"],request.form["password"]):
            banned=security_status("preceptor",row["id"])
            if banned: return white_ban_page(banned)
            session.clear(); session["role"]="preceptor"; session["user_id"]=row["id"]; session["csrf"]=secrets.token_urlsafe(24)
            return redirect(url_for("preceptor"))
        flash("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง","error")
    body="""<section class="login"><div class="card"><h1>🧘 ระบบพระอุปัชฌาย์</h1><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}">
    <label>ชื่อผู้ใช้</label><input name="username" required><label>รหัสผู้ใช้</label><input name="password" type="password" required><button class="btn primary">เข้าสู่ระบบ</button></form></div></section>"""
    return page("เข้าสู่ระบบพระอุปัชฌาย์",body)

@app.route("/preceptor", methods=["GET","POST"])
@preceptor_required
def preceptor():
    conn=db()
    if request.method=="POST":
        require_csrf(); oid=int(request.form["id"]); action=request.form["action"]
        row=conn.execute("SELECT * FROM ordination_requests WHERE id=? AND assigned_preceptor_id=?",
                         (oid,session["user_id"])).fetchone()
        if not row: flash("ไม่พบคำขอหรือคำขอนี้ไม่ได้มอบหมายให้คุณ","error")
        elif action=="approve":
            cur=conn.execute("UPDATE ordination_requests SET status='ผ่านการอนุมัติ รอเข้ารอบบวช' WHERE id=? AND assigned_preceptor_id=? AND status='รออนุมัติจากพระอุปัชฌาย์'",(oid,session["user_id"]))
            if cur.rowcount: conn.commit(); flash("อนุมัติคำขอแล้ว และย้ายเข้ารอบบวชแล้ว","success")
            else: flash("คำขอนี้ถูกดำเนินการไปแล้ว", "error")
        elif action=="reject":
            cur=conn.execute("UPDATE ordination_requests SET status='ปฏิเสธโดยพระอุปัชฌาย์' WHERE id=? AND assigned_preceptor_id=? AND status='รออนุมัติจากพระอุปัชฌาย์'",(oid,session["user_id"]))
            if cur.rowcount: conn.commit(); flash("ปฏิเสธคำขอแล้ว","success")
            else: flash("คำขอนี้ถูกดำเนินการไปแล้ว", "error")
        elif action in ("approve_preceptor", "reject_preceptor"):
            # Kept only for backward compatibility with old forms. Approval authority is Admin.
            flash("การสมัครอุปัชฌาย์ต้องให้ผู้ดูแลระบบอนุมัติ", "error")
        elif action=="delete_promotion":
            pid=int(request.form.get("id",0)); cur=conn.execute("DELETE FROM promotion_requests WHERE id=? AND preceptor_id=?",(pid,session["user_id"]))
            if cur.rowcount:
                conn.commit()
                if delete_action_security("preceptor",session["user_id"]): return white_ban_page(datetime.now()+timedelta(hours=1))
                flash("ลบประวัติคำขอเลื่อนสมณศักดิ์แล้ว","success")
        elif action=="promotion" or action=="defrock_approve" or action=="defrock_reject":
            if action=="promotion":
                fields=[request.form.get(k,"").strip() for k in ("royal_name","vassa","temple","position","current_rank","requested_rank","temple_role")]
                if not all(fields): flash("กรอกข้อมูลขอเลื่อนสมณศักดิ์ให้ครบ","error")
                else:
                    royal_name,vassa,temple,position,current_rank,requested_rank,temple_role=fields
                    conn.execute("INSERT INTO promotion_requests(preceptor_id,applicant_name,royal_name,vassa,temple,position,current_rank,requested_rank,temple_role,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(session["user_id"],royal_name,royal_name,vassa,temple,position,current_rank,requested_rank,temple_role,now()))
                    conn.commit(); flash("ส่งคำขอเลื่อนสมณศักดิ์แล้ว","success")
            else:
                did=int(request.form.get("defrock_id",0))
                status="approved" if action=="defrock_approve" else "rejected"
                cur=conn.execute("UPDATE defrock_requests SET status=?,preceptor_id=?,decided_at=? WHERE id=? AND status='pending'",(status,session["user_id"],now(),did))
                if cur.rowcount: conn.commit(); flash("ดำเนินการคำขอสึกแล้ว","success")
                else: flash("คำขอนี้ถูกดำเนินการแล้ว","error")
        elif action=="complete":
            monastic=request.form["monastic_name"]; date=request.form["ordination_date"]; temple=request.form["affiliated_temple"]
            if not monastic or not date or not temple: flash("กรอกข้อมูลหลังบวชให้ครบ","error")
            else:
                cur=conn.execute("""UPDATE ordination_requests SET status='บวชแล้ว',monastic_name=?,ordination_date=?,affiliated_temple=? WHERE id=? AND assigned_preceptor_id=? AND status='ผ่านการอนุมัติ รอเข้ารอบบวช'""",
                             (monastic,date,temple,oid,session["user_id"]))
                if cur.rowcount:
                    conn.execute("""INSERT INTO temples(name,ordination_date,temple,status,source,source_ref,person_type,created_at)
                                    SELECT ?,?,?,?,?,?,?,? WHERE NOT EXISTS (
                                      SELECT 1 FROM temples WHERE source='ordination' AND source_ref=?
                                    )""",(monastic,date,temple,"บวชแล้ว","ordination",str(oid),"พระ",now(),str(oid)))
                    conn.commit(); flash("บันทึกการบวชและเพิ่มเข้าทะเบียนวัดแล้ว","success")
                else:
                    flash("คำขอนี้บันทึกการบวชไปแล้วหรือไม่อยู่ในรอบบวช", "error")
        return redirect(url_for("preceptor"))
    assigned=conn.execute("""SELECT * FROM ordination_requests WHERE assigned_preceptor_id=? AND status='รออนุมัติจากพระอุปัชฌาย์' ORDER BY id DESC""",(session["user_id"],)).fetchall()
    queue=conn.execute("""SELECT * FROM ordination_requests WHERE assigned_preceptor_id=? AND status='ผ่านการอนุมัติ รอเข้ารอบบวช' ORDER BY id DESC""",(session["user_id"],)).fetchall()
    preceptor_apps=conn.execute("SELECT * FROM preceptor_applications WHERE status='approved' ORDER BY id DESC LIMIT 50").fetchall()
    defrocks=conn.execute("SELECT * FROM defrock_requests WHERE status='pending' ORDER BY id DESC").fetchall()
    promotions=conn.execute("SELECT * FROM promotion_requests WHERE preceptor_id=? ORDER BY id DESC",(session["user_id"],)).fetchall()
    conn.close()
    body="""<section class="section"><h1>🧘 ระบบพระอุปัชฌาย์</h1><h2>คำขอบวชที่รออนุมัติ</h2><div class="list">
    {% for x in assigned %}<article class="item"><h3>{{x.real_name}} • {{x.kind}}</h3><p>อายุ {{x.age}} • {{x.temple}} • ท่องบทสวด {{x.chant}}</p><p>วัดเกิด {{x.birth_temple}} • {{x.reason}}</p>
    <form method="post" onsubmit="return confirm('ยืนยันการดำเนินการกับคำขอบวชนี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="approve">อนุมัติ</button><button class="btn bad" name="action" value="reject">ปฏิเสธ</button></form></article>{% else %}<div class="empty">ไม่มีคำขอรออนุมัติ</div>{% endfor %}</div>
    <h2>🧘 ผู้สมัครอุปัชฌาย์ที่ Admin อนุมัติแล้ว</h2><div class="list">{% for x in preceptor_apps %}<article class="item"><h3>{{x.name}}</h3><p>พรรษา {{x.vassa}} • {{x.temple}} • <span class="badge good">ผ่านการอนุมัติจาก Admin</span></p></article>{% else %}<div class="empty">ยังไม่มีผู้สมัครที่ Admin อนุมัติ</div>{% endfor %}</div>
    <h2>🎖️ ยื่นเลื่อนสมณศักดิ์</h2><div class="card"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="promotion"><label>ชื่อราชทินนาม</label><input name="royal_name" required><label>พรรษา</label><input name="vassa" required><label>สังกัดวัด</label><select name="temple" required>{% for t in temples %}<option value="{{t}}">{{t}}</option>{% endfor %}</select><label>ตำแหน่ง</label><select name="position">{% for p in position_options %}<option>{{p}}</option>{% endfor %}</select><label>ชั้นยศปัจจุบัน</label><input name="current_rank" required><label>ชั้นยศที่จะขอเลื่อน</label><input name="requested_rank" required><label>ตำแหน่งอะไรในวัดของตัวเอง</label><input name="temple_role" required><button class="btn primary">ยื่นคำขอ</button></form></div>
    <h2>🪷 คำขอสึก</h2><div class="list">{% for x in defrocks %}<article class="item"><h3>{{x.name}}</h3><p>วัด {{x.temple}} • Discord: {{x.discord_username}}</p><p>{{x.reason}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="defrock_id" value="{{x.id}}"><button class="btn good" name="action" value="defrock_approve" onclick="return confirm('ยืนยันอนุมัติการสึก?')">อนุมัติการสึก</button> <button class="btn bad" name="action" value="defrock_reject">ไม่อนุมัติ</button></form></article>{% else %}<div class="empty">ไม่มีคำขอสึก</div>{% endfor %}</div>
    <h2>ประวัติขอเลื่อนสมณศักดิ์</h2><div class="list">{% for x in promotions %}<div class="item">{{x.royal_name}} • {{x.current_rank}} → {{x.requested_rank}} • <span class="badge">{{x.status}}</span><form method="post" style="margin-top:8px" onsubmit="return confirm('ลบประวัตินี้หรือไม่? การลบครั้งที่ 2 จะถูกระงับบัญชี 1 ชั่วโมง')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete_promotion"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form></div>{% else %}<div class="empty">ยังไม่มี</div>{% endfor %}</div>
    <h2>รอบบวช</h2><div class="list">{% for x in queue %}<article class="item"><h3>{{x.real_name}}</h3><p>{{x.kind}} • {{x.temple}}</p>
    <form class="form" method="post" onsubmit="return confirm('ยืนยันว่าบวชเสร็จแล้วและบันทึกเข้าทะเบียนวัด?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="action" value="complete">
    <label>ชื่อฉายา</label><input name="monastic_name" required><label>วันที่บวช</label><input name="ordination_date" type="date" required><label>สังกัดวัด</label><select name="affiliated_temple" required>{% for t in temples %}<option value="{{t}}">{{t}}</option>{% endfor %}</select><button class="btn primary">บันทึกว่าบวชเสร็จแล้ว</button></form></article>{% else %}<div class="empty">ยังไม่มีรอบบวช</div>{% endfor %}</div></section>"""
    return page("ระบบพระอุปัชฌาย์",body,assigned=assigned,queue=queue,preceptor_apps=preceptor_apps,defrocks=defrocks,promotions=promotions,position_options=POSITION_OPTIONS)


# ------------------------- Sangha / Temple management -------------------------
TEMPLE_OPTIONS = ["วัดเนินกรอย", "วัดไตรมิตรวิทยาราม", "วัดป่าสังฆาภร", "วัดราชบพิธสถิตมหาสีมาราม"]
TEMPLE_POSITIONS = ["เจ้าอาวาส", "รองเจ้าอาวาส", "ผู้ช่วยเจ้าอาวาส"]
RANK_OPTIONS = ["ยังไม่มีสมณศักดิ์", "พระครู", "พระราชาคณะชั้นสามัญ", "พระราชาคณะชั้นราช", "พระราชาคณะชั้นเทพ", "พระราชาคณะชั้นธรรม", "พระราชาคณะชั้นหิรัญบัฏ", "พระราชาคณะชั้นสมเด็จ", "อื่น ๆ"]

def temple_admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if session.get("role") != "temple_admin":
            return redirect(url_for("temple_admin_login"))
        return fn(*args, **kwargs)
    return wrapper

@app.route("/monks", methods=["GET", "POST"])
def monks_home():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="defrock":
            name=request.form.get("name","").strip(); reason=request.form.get("reason","").strip(); discord=request.form.get("discord_username","").strip(); temple=request.form.get("temple","").strip()
            if not name or not reason or not discord or temple not in TEMPLE_OPTIONS:
                flash("กรอกข้อมูลแจ้งสึกให้ครบและเลือกวัดให้ถูกต้อง","error")
            else:
                conn.execute("INSERT INTO defrock_requests(name,reason,discord_username,temple,created_at) VALUES(?,?,?,?,?)",(name,reason,discord,temple,now())); conn.commit(); flash("ส่งคำขอแจ้งสึกไปยังระบบพระอุปัชฌาย์แล้ว","success")
        elif action=="transfer":
            name=request.form.get("name","").strip(); reason=request.form.get("reason","").strip(); target=request.form.get("target_temple","").strip(); source=request.form.get("source_temple","").strip()
            if not name or not reason or source not in TEMPLE_OPTIONS or target not in TEMPLE_OPTIONS or source==target:
                flash("กรอกข้อมูลย้ายสังกัดให้ครบ และเลือกวัดปลายทางให้ถูกต้อง","error")
            else:
                conn.execute("INSERT INTO transfer_requests(source_temple,target_temple,name,reason,created_at) VALUES(?,?,?,?,?)",(source,target,name,reason,now())); conn.commit(); flash("ส่งคำขอย้ายสังกัดไปยังผู้ดูแลวัดปลายทางแล้ว","success")
        elif action=="contact":
            royal=request.form.get("royal_name","").strip(); subject=request.form.get("subject","").strip()
            if not royal or not subject: flash("กรอกชื่อราชทินนามและเรื่องที่จะติดต่อให้ครบ","error")
            else:
                conn.execute("INSERT INTO contact_requests(royal_name,subject,created_at) VALUES(?,?,?)",(royal,subject,now())); conn.commit(); flash("ส่งคำขอติดต่อ Admin แล้ว","success")
        conn.close(); return redirect(url_for("monks_home"))
    acts={r["kind"]:r for r in conn.execute("SELECT * FROM activities").fetchall()}; conn.close()
    body="""<section class="hero"><h1>🧘‍♂️ ระบบพระภิกษุสงฆ์</h1><p>ระบบกลางสำหรับการแจ้งสึก ย้ายสังกัด และกิจกรรมของพระภิกษุสงฆ์</p></section>
    <div class="grid">{% for t in temples %}<article class="card"><h2>🏯 {{t}}</h2><p>ระบบของวัดนี้ใช้ขั้นตอนเดียวกันกับทุกวัด</p></article>{% endfor %}</div>
    <section class="section"><div class="grid">
    <div class="card"><h2>📿 แจ้งสึก</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="defrock"><label>ชื่อหรือราชทินนาม</label><input name="name" required><label>เหตุผลที่สึก</label><textarea name="reason" required></textarea><label>ชื่อผู้ใช้ Discord</label><input name="discord_username" required><label>สังกัดวัด</label><select name="temple">{% for t in temples %}<option>{{t}}</option>{% endfor %}</select><button class="btn primary">ตกลง</button></form></div>
    <div class="card"><h2>🔄 แจ้งย้ายสังกัด</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="transfer"><label>ชื่อหรือราชทินนาม</label><input name="name" required><label>สังกัดปัจจุบัน</label><select name="source_temple">{% for t in temples %}<option>{{t}}</option>{% endfor %}</select><label>เหตุผลที่จะย้ายสังกัด</label><textarea name="reason" required></textarea><label>สังกัดวัดที่จะไป</label><select name="target_temple">{% for t in temples %}<option>{{t}}</option>{% endfor %}</select><button class="btn primary">ตกลง</button></form></div>
    {% if activity_promo.is_open %}<div class="card"><h2>🎬 กิจกรรมโปรโมทกลุ่ม</h2><form class="form" method="post" action="{{url_for('activity_submit')}}"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="kind" value="promo"><label>ชื่อหรือราชทินนาม</label><input name="royal_name" required><label>Link คลิป TikTok</label><input name="tiktok_link" type="url" required><label>สังกัดวัด</label><select name="temple">{% for t in temples %}<option>{{t}}</option>{% endfor %}</select><button class="btn primary">ส่งกิจกรรม</button></form></div>{% endif %}
    {% if activity_quiz.is_open %}<div class="card"><h2>❓ กิจกรรมตอบคำถาม</h2><p>จำนวนข้อ: {{activity_quiz.question_count}}</p><p><b>{{activity_quiz.main_question}}</b></p><form class="form" method="post" action="{{url_for('activity_submit')}}"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="kind" value="quiz"><label>ชื่อหรือราชทินนาม</label><input name="royal_name" required><label>คำตอบ</label><textarea name="answer" required></textarea><button class="btn primary">ส่งคำตอบ</button></form></div>{% endif %}
    </div></section>
    <div class="card" style="position:fixed;right:18px;bottom:18px;width:58px;height:58px;border-radius:50%;padding:0;display:grid;place-items:center;z-index:10"><button class="btn primary" style="border-radius:50%;width:58px;height:58px" onclick="document.getElementById('contactBox').style.display='block'">📩</button></div>
    <div id="contactBox" class="card" style="display:none;position:fixed;right:18px;bottom:88px;width:min(92vw,380px);z-index:11"><h2>ติดต่อ Admin</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="contact"><label>ชื่อราชทินนาม</label><input name="royal_name" required><label>เรื่องที่จะติดต่อ</label><textarea name="subject" required></textarea><button class="btn primary">ส่ง</button> <button type="button" class="btn" onclick="this.parentElement.parentElement.style.display='none'">ปิด</button></form></div>
    <div class="card"><h3>🏯 สำหรับเจ้าอาวาส/รอง/ผู้ช่วย</h3><a class="btn" href="{{url_for('temple_admin_login')}}">เข้าสู่ระบบจัดการวัด</a></div>"""
    return page("ระบบพระภิกษุสงฆ์",body,temples=TEMPLE_OPTIONS,activity_promo=acts.get("promo",{"is_open":0,"question_count":0,"main_question":""}),activity_quiz=acts.get("quiz",{"is_open":0,"question_count":0,"main_question":""}))

@app.route("/activity/submit", methods=["POST"])
def activity_submit():
    require_csrf(); kind=request.form.get("kind"); conn=db(); act=conn.execute("SELECT * FROM activities WHERE kind=?",(kind,)).fetchone()
    if not act or not act["is_open"]: conn.close(); flash("กิจกรรมนี้ยังไม่เปิด","error"); return redirect(url_for("monks_home"))
    royal=request.form.get("royal_name","").strip()
    if not royal: conn.close(); flash("กรอกชื่อหรือราชทินนามก่อน","error"); return redirect(url_for("monks_home"))
    if kind=="promo":
        link=request.form.get("tiktok_link","").strip(); temple=request.form.get("temple","").strip()
        if not link or temple not in TEMPLE_OPTIONS: flash("กรอก Link TikTok และวัดให้ถูกต้อง","error")
        else: conn.execute("INSERT INTO activity_submissions(activity_id,royal_name,tiktok_link,temple,created_at) VALUES(?,?,?,?,?)",(act["id"],royal,link,temple,now())); conn.commit(); flash("ส่งคลิปกิจกรรมให้ Admin แล้ว","success")
    else:
        ans=request.form.get("answer","").strip()
        if not ans: flash("กรอกคำตอบก่อน","error")
        else: conn.execute("INSERT INTO activity_submissions(activity_id,royal_name,answer,created_at) VALUES(?,?,?,?)",(act["id"],royal,ans,now())); conn.commit(); flash("ส่งคำตอบกิจกรรมแล้ว","success")
    conn.close(); return redirect(url_for("monks_home"))

@app.route("/death-report", methods=["GET", "POST"])
def death_report():
    """หน้าสาธารณะสำหรับแจ้งมรณภาพ และใช้ตาราง death_requests เดิมร่วมกับ Admin."""
    conn = db()
    if request.method == "POST":
        require_csrf()
        try:
            temple_id = int(request.form.get("temple_id", "0"))
        except (TypeError, ValueError):
            temple_id = 0
        row = conn.execute(
            "SELECT * FROM temples WHERE id=? AND status!='มรณภาพ'",
            (temple_id,)
        ).fetchone()
        if not row:
            flash("ไม่พบพระในทะเบียน หรือพระรูปนี้ถูกบันทึกมรณภาพแล้ว", "error")
        else:
            pending = conn.execute(
                "SELECT id FROM death_requests WHERE temple_id=? AND status='pending'",
                (temple_id,)
            ).fetchone()
            if pending:
                flash("พระรูปนี้มีคำขอแจ้งมรณภาพที่กำลังรอ Admin ตรวจสอบอยู่แล้ว", "error")
            else:
                conn.execute(
                    "INSERT INTO death_requests(temple_id,temple,name,created_at) VALUES(?,?,?,?)",
                    (row["id"], row["temple"], row["name"], now())
                )
                conn.commit()
                flash("ส่งคำขอแจ้งมรณภาพไปยัง Admin แล้ว รอการอนุมัติ", "success")
        conn.close()
        return redirect(url_for("death_report"))

    rows = conn.execute(
        "SELECT id,name,temple,status FROM temples WHERE status!='มรณภาพ' ORDER BY temple,name"
    ).fetchall()
    pending = conn.execute(
        "SELECT temple_id FROM death_requests WHERE status='pending'"
    ).fetchall()
    pending_ids = {int(x["temple_id"]) for x in pending}
    conn.close()
    body = """<section class="section"><div class="sectionhead"><div><h1>🕯️ แจ้งมรณภาพ</h1><p class="muted">เลือกพระจากทะเบียนวัด แล้วส่งคำขอให้ Admin อนุมัติก่อน</p></div><a class="btn" href="{{url_for('home')}}">← หน้าแรก</a></div>
    <div class="card"><form class="form" method="post">
    <input type="hidden" name="_csrf" value="{{csrf_token()}}">
    <label>เลือกพระภิกษุ</label>
    <select name="temple_id" required>
      <option value="">-- เลือกพระจากทะเบียนวัด --</option>
      {% for x in rows %}{% if x.id not in pending_ids %}<option value="{{x.id}}">{{x.name}} — {{x.temple}}</option>{% endif %}{% endfor %}
    </select>
    <button class="btn bad" type="submit" onclick="return confirm('ยืนยันส่งคำขอแจ้งมรณภาพให้ Admin ตรวจสอบหรือไม่?')">ส่งคำขอแจ้งมรณภาพ</button>
    </form></div>
    {% if pending_ids %}<div class="card"><b>⏳ มีคำขอที่กำลังรอ Admin ตรวจสอบอยู่ {{pending_ids|length}} รายการ</b><p class="muted">เมื่อ Admin อนุมัติ สถานะพระจะเปลี่ยนเป็น “มรณภาพ” และจะไม่สามารถแจ้งซ้ำได้</p></div>{% endif %}
    </section>"""
    return page("แจ้งมรณภาพ", body, rows=rows, pending_ids=pending_ids)

@app.route("/temple-admin/login", methods=["GET","POST"])
def temple_admin_login():
    if request.method=="POST":
        require_csrf(); conn=db(); row=conn.execute("SELECT * FROM temple_admins WHERE username=?",(request.form.get("username","").strip(),)).fetchone(); conn.close()
        if row and check_password_hash(row["password_hash"],request.form.get("password","")):
            banned=security_status("temple_admin",row["id"])
            if banned: return white_ban_page(banned)
            session.clear(); session.update(role="temple_admin",user_id=row["id"],csrf=secrets.token_urlsafe(24)); return redirect(url_for("temple_admin"))
        flash("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง","error")
    body="""<section class="login"><div class="card"><h1>🏯 ระบบเจ้าอาวาส/ผู้ดูแลวัด</h1><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อ</label><input name="username" required><label>รหัส</label><input type="password" name="password" required><button class="btn primary">เข้าสู่ระบบ</button></form></div></section>"""
    return page("เข้าสู่ระบบผู้ดูแลวัด",body)

@app.get("/temple-admin/logout")
def temple_admin_logout(): session.clear(); return redirect(url_for("home"))

@app.route("/temple-admin", methods=["GET","POST"])
@temple_admin_required
def temple_admin():
    conn=db(); me=conn.execute("SELECT * FROM temple_admins WHERE id=?",(session["user_id"],)).fetchone()
    if not me: conn.close(); session.clear(); return redirect(url_for("temple_admin_login"))
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="edit_person":
            tid=int(request.form.get("id",0)); row=conn.execute("SELECT * FROM temples WHERE id=? AND temple=?",(tid,me["temple"])).fetchone()
            if row:
                conn.execute("UPDATE temples SET name=?,ordination_date=?,position=?,status=?,person_type=? WHERE id=?",(request.form.get("name",""),request.form.get("ordination_date",""),request.form.get("position",""),request.form.get("status","บวชแล้ว"),request.form.get("person_type","พระ"),tid)); conn.commit(); flash("แก้ไขข้อมูลพระแล้ว","success")
            else: flash("ไม่พบรายชื่อในวัดของคุณ","error")
        elif action=="delete_request":
            tid=int(request.form.get("id",0)); row=conn.execute("SELECT id FROM temples WHERE id=? AND temple=?",(tid,me["temple"])).fetchone()
            if row:
                conn.execute("INSERT INTO temple_delete_requests(temple_id,temple_admin_id,reason,created_at) VALUES(?,?,?,?)",(tid,me["id"],request.form.get("reason",""),now())); conn.commit()
                if delete_action_security("temple_admin",me["id"]): return white_ban_page(datetime.now()+timedelta(hours=1))
                flash("ส่งคำขอลบไปให้ Admin แล้ว","success")
        elif action=="salary":
            setting=conn.execute("SELECT is_open FROM salary_settings WHERE id=1").fetchone()
            try: total=int(request.form.get("total_works","0"))
            except ValueError: total=-1
            channel=request.form.get("payment_channel","").strip()
            if not setting["is_open"]: flash("ขณะนี้ Admin ยังไม่เปิดรับคำขอเงินเดือน","error")
            elif not me["employee_id"] or total<0 or not channel: flash("กรอกข้อมูลเบิกเงินเดือนให้ครบ","error")
            else:
                dup=conn.execute("SELECT id FROM salary_requests WHERE employee_id=? AND status='pending'",(me["employee_id"],)).fetchone()
                if dup: flash("มีคำขอเงินเดือนที่กำลังรออนุมัติอยู่แล้ว","error")
                else:
                    conn.execute("INSERT INTO salary_requests(employee_id,name,temple,total_works,payment_channel,created_at) VALUES(?,?,?,?,?,?)",(me["employee_id"],me["royal_name"],me["temple"],total,channel,now())); conn.commit(); flash("ส่งคำขอเงินเดือนแล้ว","success")
        elif action=="transfer":
            name=request.form.get("name","").strip(); target=request.form.get("target_temple","").strip(); reason=request.form.get("reason"," ").strip()
            row=conn.execute("SELECT id FROM temples WHERE temple=? AND name=? ORDER BY id DESC LIMIT 1",(me["temple"],name)).fetchone()
            if not row or target not in TEMPLE_OPTIONS or target==me["temple"]: flash("ไม่พบรายชื่อหรือเลือกวัดปลายทางไม่ถูกต้อง","error")
            else:
                conn.execute("INSERT INTO transfer_requests(source_temple,target_temple,name,reason,requester_admin_id,created_at) VALUES(?,?,?,?,?,?)",(me["temple"],target,name,reason,me["id"],now())); conn.commit(); flash("ส่งคำขอย้ายสังกัดไปยังวัดปลายทางแล้ว","success")
        elif action=="accept_transfer":
            rid=int(request.form.get("id",0)); tr=conn.execute("SELECT * FROM transfer_requests WHERE id=? AND target_temple=? AND status='pending'",(rid,me["temple"])).fetchone()
            if tr:
                person=conn.execute("SELECT id FROM temples WHERE temple=? AND name=? ORDER BY id DESC LIMIT 1",(tr["source_temple"],tr["name"])).fetchone()
                if person:
                    conn.execute("UPDATE temples SET temple=? WHERE id=?",(me["temple"],person["id"]))
                    conn.execute("UPDATE transfer_requests SET status='approved',receiver_admin_id=?,decided_at=? WHERE id=?",(me["id"],now(),rid)); conn.commit(); flash("รับพระเข้าวัดแล้ว และปรับทะเบียนวัดหลักทันที","success")
                else: flash("ไม่พบรายชื่อในวัดต้นทาง","error")
        elif action=="reject_transfer":
            rid=int(request.form.get("id",0)); cur=conn.execute("UPDATE transfer_requests SET status='rejected',receiver_admin_id=?,decided_at=? WHERE id=? AND target_temple=? AND status='pending'",(me["id"],now(),rid,me["temple"])); conn.commit() if cur.rowcount else None; flash("ปฏิเสธคำขอย้ายแล้ว","success")
        conn.close(); return redirect(url_for("temple_admin"))
    people=conn.execute("SELECT * FROM temples WHERE temple=? ORDER BY id DESC",(me["temple"],)).fetchall()
    incoming=conn.execute("SELECT * FROM transfer_requests WHERE target_temple=? AND status='pending' ORDER BY id DESC",(me["temple"],)).fetchall()
    outgoing=conn.execute("SELECT * FROM transfer_requests WHERE requester_admin_id=? ORDER BY id DESC",(me["id"],)).fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><div><h1>🏯 {{me.royal_name}}</h1><p>{{me.temple}} • {{me.position}}</p></div><a class="btn" href="{{url_for('temple_admin_logout')}}">ออกจากระบบ</a></div>
    <div class="card"><h2>👥 ทะเบียนพระ/เณรในวัดของฉัน</h2>{% for x in people %}<article class="item"><h3>{{x.person_type or 'พระ'}} {{x.name}}</h3><p>{{x.position or '-'}}</p><button class="btn" type="button" onclick="document.getElementById('e{{x.id}}').style.display='block'">เปลี่ยนชื่อ/แก้ไขข้อมูล</button> <form method="post" style="display:inline" onsubmit="return confirm('ส่งคำขอลบรายชื่อนี้ให้ Admin หรือไม่?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete_request"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form><div id="e{{x.id}}" class="card" style="display:none"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="edit_person"><input type="hidden" name="id" value="{{x.id}}"><label>ประเภท</label><select name="person_type"><option value="พระ" {% if (x.person_type or 'พระ')=='พระ' %}selected{% endif %}>พระ</option><option value="เณร" {% if x.person_type=='เณร' %}selected{% endif %}>เณร</option></select><label>ชื่อ/ฉายา</label><input name="name" value="{{x.name}}" required><label>วันที่บวช</label><input name="ordination_date" value="{{x.ordination_date}}"><label>ตำแหน่ง</label><select name="position">{% for p in position_options %}<option {% if p==x.position %}selected{% endif %}>{{p}}</option>{% endfor %}</select><label>สถานะ</label><input name="status" value="{{x.status}}"><button class="btn primary">บันทึก</button></form></div></article>{% else %}<div class="empty">ยังไม่มีรายชื่อ</div>{% endfor %}</div>
    <div class="card"><h2>🔄 คำขอย้ายเข้าสังกัด {{me.temple}}</h2>{% for x in incoming %}<article class="item"><h3>{{x.name}}</h3><p>จาก {{x.source_temple}} • {{x.reason}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="accept_transfer">อนุมัติรับเข้า</button> <button class="btn bad" name="action" value="reject_transfer">ไม่อนุมัติ</button></form></article>{% else %}<div class="empty">ไม่มีคำขอย้ายเข้าสังกัด</div>{% endfor %}</div>
    <div class="card"><h2>📤 แจ้งย้ายสังกัด</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="transfer"><label>ชื่อ/ราชทินนาม</label><input name="name" required><label>เหตุผล</label><textarea name="reason" required></textarea><label>วัดที่จะไป</label><select name="target_temple">{% for t in temples %}{% if t!=me.temple %}<option>{{t}}</option>{% endif %}{% endfor %}</select><button class="btn primary">ส่งคำขอย้าย</button></form></div>
    <div class="card"><h2>💰 เบิกเงินเดือน</h2><p>ใช้ฐานคำขอเงินเดือนเดียวกับระบบพนักงาน</p>{% if salary_open %}<form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="salary"><label>ผลงานทั้งหมด</label><input name="total_works" type="number" min="0" value="0" required><label>ช่องทางรับเงิน</label><input name="payment_channel" required placeholder="พร้อมเพย์/บัญชี"><button class="btn primary">ส่งคำขอเงินเดือน</button></form>{% else %}<p>Admin ยังไม่เปิดรับคำขอเงินเดือน</p>{% endif %}</div></section>"""
    c2=db(); salary_open=bool(c2.execute("SELECT is_open FROM salary_settings WHERE id=1").fetchone()["is_open"]); c2.close()
    return page("ระบบจัดการวัด",body,me=me,people=people,incoming=incoming,outgoing=outgoing,temples=TEMPLE_OPTIONS,position_options=POSITION_OPTIONS,salary_open=salary_open)

# ------------------------- Admin additions -------------------------
@app.route("/admin/temple-admins", methods=["GET","POST"])
@admin_required
def admin_temple_admins():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="add":
            username=request.form.get("username","").strip(); password=request.form.get("password",""); royal=request.form.get("royal_name","").strip(); temple=request.form.get("temple",""); pos=request.form.get("position","")
            if not username or not password or not royal or temple not in TEMPLE_OPTIONS or pos not in TEMPLE_POSITIONS: flash("กรอกข้อมูลบัญชีผู้ดูแลวัดให้ครบ","error")
            elif conn.execute("SELECT id FROM temple_admins WHERE username=?",(username,)).fetchone() or conn.execute("SELECT id FROM employees WHERE username=?",(username,)).fetchone(): flash("ชื่อผู้ใช้นี้มีอยู่แล้ว","error")
            else:
                cur=conn.execute("INSERT INTO employees(username,password_hash,display_name,position,created_at) VALUES(?,?,?,?,?)",(username,generate_password_hash(password),royal,pos,now())); eid=cur.lastrowid
                conn.execute("INSERT INTO temple_admins(username,password_hash,royal_name,temple,position,employee_id,created_at) VALUES(?,?,?,?,?,?,?)",(username,generate_password_hash(password),royal,temple,pos,eid,now())); conn.commit(); flash("เพิ่มบัญชีเจ้าอาวาส/ผู้ดูแลวัดแล้ว และเชื่อมกับระบบพนักงานแล้ว","success")
        elif action=="delete":
            tid=int(request.form.get("id",0)); row=conn.execute("SELECT employee_id FROM temple_admins WHERE id=?",(tid,)).fetchone()
            if row:
                conn.execute("DELETE FROM temple_admins WHERE id=?",(tid,));
                if row["employee_id"]: conn.execute("DELETE FROM employees WHERE id=?",(row["employee_id"],))
                conn.commit(); flash("ลบบัญชีผู้ดูแลวัดแล้ว","success")
        return redirect(url_for("admin_temple_admins"))
    rows=conn.execute("SELECT * FROM temple_admins ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>🏯 เพิ่มเจ้าอาวาส/ผู้ดูแลวัด</h1><a class="btn" href="{{url_for('admin')}}">← หลังบ้าน</a></div><div class="card"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add"><label>ชื่อผู้ใช้</label><input name="username" required><label>รหัส</label><input name="password" type="password" required><label>ชื่อราชทินนาม</label><input name="royal_name" required><label>สังกัดวัด</label><select name="temple">{% for t in temples %}<option>{{t}}</option>{% endfor %}</select><label>ตำแหน่งภายในวัด</label><select name="position">{% for p in temple_positions %}<option>{{p}}</option>{% endfor %}</select><button class="btn primary">เพิ่มบัญชี</button></form></div><div class="list">{% for x in rows %}<div class="item"><b>{{x.royal_name}}</b> • {{x.temple}} • {{x.position}} • {{x.username}} <form method="post" style="display:inline" onsubmit="return confirm('ลบบัญชีนี้หรือไม่?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form></div>{% endfor %}</div></section>"""
    return page("เพิ่มเจ้าอาวาส",body,rows=rows,temples=TEMPLE_OPTIONS,temple_positions=TEMPLE_POSITIONS)

@app.route("/admin/promotion", methods=["GET","POST"])
@admin_required
def admin_promotion():
    conn=db()
    if request.method=="POST":
        require_csrf(); rid=int(request.form.get("id",0)); action=request.form.get("action"); row=conn.execute("SELECT * FROM promotion_requests WHERE id=? AND status='pending'",(rid,)).fetchone()
        if row:
            if action=="approve":
                conn.execute("INSERT INTO promotion_history(employee_id,applicant_name,royal_name,vassa,temple,position,current_rank,requested_rank,temple_role,approved_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(row["employee_id"],row["applicant_name"],row["royal_name"],row["vassa"],row["temple"],row["position"],row["current_rank"],row["requested_rank"],row["temple_role"],now()))
                if row["employee_id"]: conn.execute("UPDATE employees SET position=? WHERE id=?",(row["position"],row["employee_id"]))
                conn.execute("DELETE FROM promotion_requests WHERE id=?",(rid,)); conn.commit(); flash("อนุมัติเลื่อนสมณศักดิ์และย้ายรายการไปประวัติแล้ว","success")
            elif action=="reject": conn.execute("DELETE FROM promotion_requests WHERE id=?",(rid,)); conn.commit(); flash("ไม่อนุมัติคำขอเลื่อนสมณศักดิ์แล้ว","success")
        return redirect(url_for("admin_promotion"))
    rows=conn.execute("SELECT * FROM promotion_requests WHERE status='pending' ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>🎖️ อนุมัติเลื่อนสมณศักดิ์</h1><a class="btn" href="{{url_for('admin')}}">← หลังบ้าน</a></div><div class="list">{% for x in rows %}<article class="item"><h3>{{x.royal_name}}</h3><p>พรรษา {{x.vassa}} • {{x.temple}} • {{x.position}}</p><p>ชั้นยศปัจจุบัน: {{x.current_rank}} → ขอ: {{x.requested_rank}}</p><p>ตำแหน่งในวัด: {{x.temple_role}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="approve">อนุมัติ</button> <button class="btn bad" name="action" value="reject">ไม่อนุมัติ</button></form></article>{% else %}<div class="empty">ไม่มีคำขอรออนุมัติ</div>{% endfor %}</div></section>"""
    return page("อนุมัติเลื่อนสมณศักดิ์",body,rows=rows)

@app.route("/admin/defrock", methods=["GET","POST"])
@admin_required
def admin_defrock():
    conn=db()
    if request.method=="POST":
        require_csrf(); rid=int(request.form.get("id",0)); action=request.form.get("action")
        if action=="send":
            pid=int(request.form.get("preceptor_id",0)); cur=conn.execute("UPDATE defrock_requests SET preceptor_id=? WHERE id=? AND status='pending'",(pid,rid)); conn.commit() if cur.rowcount else None; flash("ส่งคำขอสึกไปยังพระอุปัชฌาย์แล้ว","success")
        elif action=="delete": conn.execute("DELETE FROM defrock_requests WHERE id=?",(rid,)); conn.commit(); flash("ลบคำขอสึกแล้ว","success")
        return redirect(url_for("admin_defrock"))
    rows=conn.execute("SELECT * FROM defrock_requests WHERE status='pending' ORDER BY id DESC").fetchall(); pre=conn.execute("SELECT * FROM preceptors ORDER BY id").fetchall(); conn.close()
    body="""<section class="section"><h1>🧘 คำขอสึก</h1><div class="list">{% for x in rows %}<article class="item"><h3>{{x.name}}</h3><p>{{x.temple}} • Discord {{x.discord_username}}</p><p>{{x.reason}}</p><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><label>พระอุปัชฌาย์</label><select name="preceptor_id">{% for p in pre %}<option value="{{p.id}}">{{p.display_name or p.username}}</option>{% endfor %}</select><button class="btn primary" name="action" value="send">ส่งต่อ</button><button class="btn bad" name="action" value="delete">ลบ</button></form></article>{% else %}<div class="empty">ไม่มีคำขอสึก</div>{% endfor %}</div></section>"""
    return page("คำขอสึก",body,rows=rows,pre=pre)

@app.route("/admin/temple-requests", methods=["GET","POST"])
@admin_required
def admin_temple_requests():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); rid=int(request.form.get("id",0))
        if action in ("approve_delete","reject_delete"):
            row=conn.execute("SELECT * FROM temple_delete_requests WHERE id=? AND status='pending'",(rid,)).fetchone()
            if row:
                if action=="approve_delete": conn.execute("DELETE FROM temples WHERE id=?",(row["temple_id"],))
                conn.execute("UPDATE temple_delete_requests SET status=?,created_at=created_at WHERE id=?",("approved" if action=="approve_delete" else "rejected",rid)); conn.commit(); flash("ดำเนินการคำขอลบทะเบียนแล้ว","success")
        return redirect(url_for("admin_temple_requests"))
    rows=conn.execute("SELECT r.*,t.name,t.temple FROM temple_delete_requests r LEFT JOIN temples t ON t.id=r.temple_id WHERE r.status='pending' ORDER BY r.id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🏯 คำขอลบคนออกจากวัด</h1><div class="list">{% for x in rows %}<article class="item"><h3>{{x.name}}</h3><p>{{x.temple}} • {{x.reason or 'ไม่ได้ระบุเหตุผล'}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="approve_delete">อนุมัติ</button> <button class="btn bad" name="action" value="reject_delete">ไม่อนุมัติ</button></form></article>{% else %}<div class="empty">ไม่มีคำขอ</div>{% endfor %}</div></section>"""
    return page("คำขอลบคนออกจากวัด",body,rows=rows)

@app.route("/admin/activities", methods=["GET","POST"])
@admin_required
def admin_activities():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); kind=request.form.get("kind")
        if action=="toggle":
            val=1 if request.form.get("is_open")=="1" else 0; conn.execute("UPDATE activities SET is_open=? WHERE kind=?",(val,kind)); conn.commit(); flash("เปลี่ยนสถานะกิจกรรมแล้ว","success")
        elif action=="quiz_setup":
            try: count=max(1,int(request.form.get("question_count","1")))
            except ValueError: count=1
            q=request.form.get("main_question","").strip(); conn.execute("UPDATE activities SET question_count=?,main_question=? WHERE kind='quiz'",(count,q)); conn.commit(); flash("บันทึกกิจกรรมตอบคำถามแล้ว","success")
        elif action=="decision":
            sid=int(request.form.get("id",0)); st="approved" if request.form.get("decision")=="approve" else "rejected"; conn.execute("UPDATE activity_submissions SET status=? WHERE id=?",(st,sid)); conn.commit(); flash("ดำเนินการคำขอกิจกรรมแล้ว","success")
        return redirect(url_for("admin_activities"))
    acts={r["kind"]:r for r in conn.execute("SELECT * FROM activities").fetchall()}; subs=conn.execute("SELECT s.*,a.kind FROM activity_submissions s JOIN activities a ON a.id=s.activity_id WHERE s.status='pending' ORDER BY s.id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🎯 จัดกิจกรรม</h1><div class="grid"><div class="card"><h2>🎬 จัดกิจกรรมโปรโมทกลุ่ม</h2><p>สถานะ: {{'เริ่มกิจกรรม' if promo.is_open else 'ไม่เริ่ม'}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="kind" value="promo"><input type="hidden" name="is_open" value="{{0 if promo.is_open else 1}}"><button class="btn primary">{{'ไม่เริ่มกิจกรรม' if promo.is_open else 'เริ่มกิจกรรม'}}</button></form></div><div class="card"><h2>❓ ตอบคำถาม</h2><p>สถานะ: {{'เริ่มกิจกรรม' if quiz.is_open else 'ไม่เริ่ม'}}</p><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="quiz_setup"><label>จำนวนข้อ</label><input name="question_count" type="number" min="1" value="{{quiz.question_count or 1}}"><label>คำถามหลัก</label><textarea name="main_question">{{quiz.main_question}}</textarea><button class="btn primary">บันทึกคำถาม</button></form><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="kind" value="quiz"><input type="hidden" name="is_open" value="{{0 if quiz.is_open else 1}}"><button class="btn">{{'ไม่เริ่มกิจกรรม' if quiz.is_open else 'เริ่มกิจกรรม'}}</button></form></div></div><h2>📨 คำขอส่งกิจกรรม</h2><div class="list">{% for x in subs %}<article class="item"><h3>{{x.royal_name}}</h3>{% if x.kind=='promo' %}<p>🎬 {{x.temple}} • {{x.tiktok_link}}</p>{% else %}<p>❓ {{x.answer}}</p>{% endif %}<form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="decision" onclick="this.form.decision.value='approve'">อนุมัติ</button><button class="btn bad" name="action" value="decision" onclick="this.form.decision.value='reject'">ไม่อนุมัติ</button><input type="hidden" name="decision" value="approve"></form></article>{% else %}<div class="empty">ไม่มีคำขอกิจกรรม</div>{% endfor %}</div></section>"""
    return page("จัดกิจกรรม",body,promo=acts.get("promo"),quiz=acts.get("quiz"),subs=subs)

@app.route("/admin/contacts", methods=["GET","POST"])
@admin_required
def admin_contacts():
    conn=db()
    if request.method=="POST":
        require_csrf(); rid=int(request.form.get("id",0)); st="processing" if request.form.get("action")=="process" else "rejected"; conn.execute("UPDATE contact_requests SET status=?,decided_at=? WHERE id=? AND status='pending'",(st,now(),rid)); conn.commit(); flash("ดำเนินการคำขอติดต่อแล้ว","success"); return redirect(url_for("admin_contacts"))
    rows=conn.execute("SELECT * FROM contact_requests WHERE status='pending' ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>📩 คำขอติดต่อ Admin</h1><div class="list">{% for x in rows %}<article class="item"><h3>{{x.royal_name}}</h3><p style="white-space:pre-wrap">{{x.subject}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="process">ดำเนินการโดยเร็วที่สุด</button> <button class="btn bad" name="action" value="reject">ปฏิเสธ</button></form></article>{% else %}<div class="empty">ไม่มีคำขอติดต่อ</div>{% endfor %}</div></section>"""
    return page("คำขอติดต่อ Admin",body,rows=rows)



# ============================================================
# Extended modules: board / chat / invitations / complaints /
# vinaya / death / documents / announcements / blessings
# ============================================================

EVENT_TYPES=["งานแต่ง","งานศพ","งานบวช","งานเจริญพระพุทธมนต์","งานพระราชพิธี","งานทำบุญบ้าน","งานขึ้นบ้านใหม่","งานบุญทั่วไป"]
BOARD_DEFAULTS=[
 ("สมเด็จพระสังฆราช","center","","",1),("เจ้าคณะใหญ่ธรรมยุต","left","","",2),("เจ้าคณะใหญ่หนเหนือ","left","เจ้าคณะใหญ่ธรรมยุต","",3),("เจ้าคณะภาค 2","left","เจ้าคณะใหญ่ธรรมยุต","",4),("เจ้าคณะจังหวัดเพชรบูรณ์","left","เจ้าคณะภาค 2","",5),("เจ้าคณะกรุงเทพฯธรรมยุต","left","เจ้าคณะใหญ่ธรรมยุต","",6),("เจ้าคณะอำเภอชนแดน","left","เจ้าคณะจังหวัดเพชรบูรณ์","",7),("เจ้าคณะตำบลชนแดน","left","เจ้าคณะอำเภอชนแดน","",8),("เจ้าอาวาสวัดราชบพิธสถิตมหาสีมาราม","left","เจ้าคณะตำบลชนแดน","",9),("เจ้าอาวาสวัดป่าสังฆาภร","left","เจ้าคณะตำบลชนแดน","",10),("รองเจ้าอาวาส","left","เจ้าอาวาสวัดราชบพิธสถิตมหาสีมาราม","",11),("ผู้ช่วยเจ้าอาวาส","left","เจ้าอาวาสวัดราชบพิธสถิตมหาสีมาราม","",12),("รองเจ้าอาวาส","left","เจ้าอาวาสวัดป่าสังฆาภร","",13),("ผู้ช่วยเจ้าอาวาส","left","เจ้าอาวาสวัดป่าสังฆาภร","",14),
 ("เจ้าคณะใหญ่มหานิกาย","right","","",2),("เจ้าคณะใหญ่หนกลาง","right","เจ้าคณะใหญ่มหานิกาย","",3),("เจ้าคณะภาค 1","right","เจ้าคณะใหญ่มหานิกาย","",4),("เจ้าคณะจังหวัดกำแพงเพชร","right","เจ้าคณะภาค 1","",5),("เจ้าคณะกรุงเทพฯมหานิกาย","right","เจ้าคณะใหญ่มหานิกาย","",6),("เจ้าคณะอำเภอไทรงาม","right","เจ้าคณะจังหวัดกำแพงเพชร","",7),("เจ้าอาวาสวัดเนินกรอย","right","เจ้าคณะอำเภอไทรงาม","",8),("เจ้าอาวาสวัดไตรมิตรวิทยาราม","right","เจ้าคณะอำเภอไทรงาม","",9),("รองเจ้าอาวาส","right","เจ้าอาวาสวัดเนินกรอย","",10),("ผู้ช่วยเจ้าอาวาส","right","เจ้าอาวาสวัดเนินกรอย","",11),("รองเจ้าอาวาส","right","เจ้าอาวาสวัดไตรมิตรวิทยาราม","",12),("ผู้ช่วยเจ้าอาวาส","right","เจ้าอาวาสวัดไตรมิตรวิทยาราม","",13)
]

def seed_board():
    conn=db()
    if conn.execute("SELECT COUNT(*) n FROM board_members").fetchone()["n"]==0:
        for role,side,parent,name,order in BOARD_DEFAULTS:
            conn.execute("INSERT INTO board_members(role,side,parent_role,name,temple,sort_order) VALUES(?,?,?,?,?,?)",(role,side,parent,name,"",order))
        conn.commit()
    conn.close()
seed_board()

def security_key_for_session():
    role=session.get("role")
    if role in ("employee","preceptor","temple_admin","vinaya"):
        return role, str(session.get("user_id") or session.get("vinaya_id") or "")
    return None, None

def security_status(role, account_id):
    if not role or not account_id or role == "admin": return None
    conn=db(); row=conn.execute("SELECT banned_until FROM account_security WHERE role=? AND account_id=?",(role,str(account_id))).fetchone(); conn.close()
    if not row or not row["banned_until"]: return None
    try:
        until=datetime.strptime(row["banned_until"], "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None
    if datetime.now() >= until:
        conn=db(); conn.execute("UPDATE account_security SET banned_until='' WHERE role=? AND account_id=?",(role,str(account_id))); conn.commit(); conn.close(); return None
    return until

def delete_action_security(role, account_id):
    # Admin is exempt. The second deletion within the account lifetime triggers a 1-hour ban.
    if not role or not account_id or role == "admin": return False
    conn=db(); row=conn.execute("SELECT delete_count FROM account_security WHERE role=? AND account_id=?",(role,str(account_id))).fetchone()
    count=(int(row["delete_count"]) if row else 0)+1
    banned_until=''
    if count >= 2:
        banned_until=(datetime.now()+timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("""INSERT INTO account_security(role,account_id,delete_count,banned_until,created_at) VALUES(?,?,?,?,?)
                  ON CONFLICT(role,account_id) DO UPDATE SET delete_count=excluded.delete_count,banned_until=excluded.banned_until""",
                 (role,str(account_id),count,banned_until,now()))
    conn.commit(); conn.close()
    if banned_until:
        session.clear()
        return True
    return False

def white_ban_page(until):
    remaining=max(0,int((until-datetime.now()).total_seconds())) if until else 0
    mins=(remaining+59)//60
    return render_template_string("""<!doctype html><html lang='th'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>ถูกระงับชั่วคราว</title><style>html,body{margin:0;width:100%;height:100%;background:#fff}</style></head><body><script>document.title='ถูกระงับชั่วคราว';</script></body></html>"""), 403

def require_chat_user():
    uid=session.get("chat_user_id")
    if not uid:
        return False
    conn=db(); row=conn.execute("SELECT id FROM chat_users WHERE id=?",(uid,)).fetchone(); conn.close()
    return bool(row)

def chat_user_row():
    uid=session.get("chat_user_id")
    if not uid: return None
    conn=db(); row=conn.execute("SELECT u.*,p.display_name,p.avatar_file,p.bio FROM chat_users u LEFT JOIN chat_profiles p ON p.user_id=u.id WHERE u.id=?",(uid,)).fetchone(); conn.close(); return row

def chat_profile_name(user_id):
    conn=db(); row=conn.execute("SELECT u.username,COALESCE(p.display_name,'') display_name FROM chat_users u LEFT JOIN chat_profiles p ON p.user_id=u.id WHERE u.id=?",(user_id,)).fetchone(); conn.close()
    return ((row["display_name"] or row["username"]) if row else "ผู้ใช้")

def actor_id():
    if session.get("role")=="temple_admin": return "temple_admin:"+str(session.get("user_id"))
    if session.get("role")=="vinaya": return "vinaya:"+str(session.get("vinaya_id"))
    if session.get("role")=="admin": return "admin:"+str(ADMIN_USER)
    if session.get("chat_user_id"): return "chatuser:"+str(session["chat_user_id"])
    if "visitor_id" not in session: session["visitor_id"]=secrets.token_urlsafe(12)
    return "visitor:"+session["visitor_id"]

def actor_name():
    if session.get("role")=="temple_admin":
        conn=db(); r=conn.execute("SELECT royal_name FROM temple_admins WHERE id=?",(session.get("user_id"),)).fetchone(); conn.close(); return r["royal_name"] if r else "ผู้ดูแลวัด"
    if session.get("role")=="vinaya":
        conn=db(); r=conn.execute("SELECT royal_name FROM vinaya_officers WHERE id=?",(session.get("vinaya_id"),)).fetchone(); conn.close(); return r["royal_name"] if r else "พระวินยาธิการ"
    if session.get("chat_user_id"): return chat_profile_name(session["chat_user_id"])
    return session.get("visitor_name") or "ผู้ติดต่อ"

def chat_access(row):
    if not row or row["closed"]: return False
    a=actor_id()
    if a in (row["actor_a"],row["actor_b"]): return True
    if session.get("role")=="temple_admin":
        conn=db(); me=conn.execute("SELECT temple FROM temple_admins WHERE id=?",(session.get("user_id"),)).fetchone(); conn.close()
        if me and row["temple"]==me["temple"]: return True
    if session.get("role")=="admin" and row["actor_b"]=="admin:"+ADMIN_USER: return True
    if session.get("role")=="vinaya":
        conn=db(); ok=bool(conn.execute("SELECT enabled FROM vinaya_officers WHERE id=?",(session.get("vinaya_id"),)).fetchone()["enabled"]); conn.close(); return ok
    return False

def create_chat(kind,title,a,b,temple="",visitor_name=""):
    conn=db(); r=conn.execute("SELECT * FROM chats WHERE kind=? AND actor_a=? AND actor_b=? AND closed=0 ORDER BY id DESC LIMIT 1",(kind,a,b)).fetchone()
    if not r:
        r=conn.execute("SELECT * FROM chats WHERE kind=? AND actor_a=? AND actor_b=? AND closed=0 ORDER BY id DESC LIMIT 1",(kind,b,a)).fetchone()
    if r: conn.close(); return r["id"]
    cur=conn.execute("INSERT INTO chats(kind,title,actor_a,actor_b,temple,visitor_name,created_at) VALUES(?,?,?,?,?,?,?)",(kind,title,a,b,temple,visitor_name,now())); conn.commit(); cid=cur.lastrowid; conn.close(); return cid

@app.get("/board")
def board():
    conn=db(); rows=conn.execute("SELECT * FROM board_members ORDER BY side,sort_order,id").fetchall(); conn.close()
    body="""<section class="section"><h1>🏛️ บอร์ดบริหารคณะสงฆ์จำลอง</h1><p>ข้อมูลทั้งหมดเป็นข้อมูลจำลองสำหรับระบบนี้</p><div style="display:grid;grid-template-columns:1fr 1.2fr 1fr;gap:14px;align-items:start"><div class="card"><h2>ฝ่ายธรรมยุต</h2>{% for x in left %}<article class="item"><b>{{x.role}}</b><br>รูป: {{x.photo or '-'}}<br>ชื่อ: {{x.name or 'ว่าง'}}<br>วัด: {{x.temple or 'ว่าง'}}{% if x.role.startswith('เจ้าอาวาส') %}<small> • มีรอง/ผู้ช่วยในรายการย่อย</small>{% endif %}</article>{% endfor %}</div><div class="card"><h2 style="text-align:center">สมเด็จพระสังฆราช</h2>{% for x in center %}<article class="item"><b>{{x.role}}</b><br>รูป: {{x.photo or '-'}}<br>ชื่อ: {{x.name or 'ว่าง'}}<br>วัด: {{x.temple or 'ว่าง'}}</article>{% endfor %}</div><div class="card"><h2>ฝ่ายมหานิกาย</h2>{% for x in right %}<article class="item"><b>{{x.role}}</b><br>รูป: {{x.photo or '-'}}<br>ชื่อ: {{x.name or 'ว่าง'}}<br>วัด: {{x.temple or 'ว่าง'}}</article>{% endfor %}</div></div></section>"""
    return page("บอร์ดบริหาร",body,left=[x for x in rows if x["side"]=="left"],center=[x for x in rows if x["side"]=="center"],right=[x for x in rows if x["side"]=="right"])

@app.route("/admin/board",methods=["GET","POST"])
@admin_required
def admin_board():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); bid=int(request.form.get("id",0))
        if action=="add": conn.execute("INSERT INTO board_members(role,side,parent_role,name,temple,photo,sort_order) VALUES(?,?,?,?,?,?,?)",(request.form["role"],request.form["side"],request.form.get("parent_role",""),request.form.get("name",""),request.form.get("temple",""),request.form.get("photo",""),int(request.form.get("sort_order",99))))
        elif action=="edit": conn.execute("UPDATE board_members SET role=?,side=?,parent_role=?,name=?,temple=?,photo=?,sort_order=? WHERE id=?",(request.form["role"],request.form["side"],request.form.get("parent_role",""),request.form.get("name",""),request.form.get("temple",""),request.form.get("photo",""),int(request.form.get("sort_order",99)),bid))
        elif action=="delete": conn.execute("DELETE FROM board_members WHERE id=?",(bid,))
        conn.commit(); conn.close(); return redirect(url_for("admin_board"))
    rows=conn.execute("SELECT * FROM board_members ORDER BY side,sort_order,id").fetchall(); conn.close()
    body="""<section class="section"><h1>🏛️ คณะบริหารคณะสงฆ์</h1><div class="card"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add"><label>ตำแหน่ง</label><input name="role" required><label>ฝ่าย</label><select name="side"><option value="center">กลาง</option><option value="left">ธรรมยุต</option><option value="right">มหานิกาย</option></select><label>ตำแหน่งแม่</label><input name="parent_role"><label>รูป/ลิงก์รูป</label><input name="photo"><label>ชื่อ</label><input name="name"><label>วัด</label><select name="temple"><option value="">ว่าง</option>{% for t in temples %}<option>{{t}}</option>{% endfor %}</select><label>ลำดับ</label><input name="sort_order" type="number" value="99"><button class="btn primary">เพิ่ม</button></form></div><div class="list">{% for x in rows %}<article class="item"><b>{{x.role}}</b> • {{'ธรรมยุต' if x.side=='left' else ('มหานิกาย' if x.side=='right' else 'กลาง')}} • {{x.name or 'ว่าง'}} • {{x.temple or 'ว่าง'}}<button class="btn" type="button" onclick="document.getElementById('b{{x.id}}').style.display='block'">แก้ไข</button><form method="post" style="display:inline"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad" onclick="return confirm('ลบรายการนี้?')">ลบ</button></form><div id="b{{x.id}}" class="card" style="display:none"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="edit"><input type="hidden" name="id" value="{{x.id}}"><input name="role" value="{{x.role}}"><select name="side"><option value="center" {% if x.side=='center' %}selected{% endif %}>กลาง</option><option value="left" {% if x.side=='left' %}selected{% endif %}>ธรรมยุต</option><option value="right" {% if x.side=='right' %}selected{% endif %}>มหานิกาย</option></select><input name="parent_role" value="{{x.parent_role}}"><input name="photo" value="{{x.photo}}"><input name="name" value="{{x.name}}"><select name="temple"><option value="">ว่าง</option>{% for t in temples %}<option {% if x.temple==t %}selected{% endif %}>{{t}}</option>{% endfor %}</select><input name="sort_order" type="number" value="{{x.sort_order}}"><button class="btn primary">บันทึก</button></form></div></article>{% endfor %}</div></section>"""
    return page("จัดการคณะบริหาร",body,rows=rows)

@app.route("/chat/register",methods=["GET","POST"])
def chat_register():
    if request.method=="POST":
        require_csrf(); username=request.form.get("username","").strip()
        if len(username)<2 or len(username)>32:
            flash("ชื่อผู้ใช้ต้องมี 2-32 ตัวอักษร","error")
        else:
            conn=db(); row=conn.execute("SELECT id FROM chat_users WHERE username=?",(username,)).fetchone()
            if row:
                uid=row["id"]
            else:
                cur=conn.execute("INSERT INTO chat_users(username,created_at) VALUES(?,?)",(username,now())); uid=cur.lastrowid
                conn.execute("INSERT INTO chat_profiles(user_id,display_name,updated_at) VALUES(?,?,?)",(uid,username,now())); conn.commit()
            conn.close(); session["chat_user_id"]=uid; flash("เข้าสู่บัญชีแชทแล้ว","success"); return redirect(url_for("chat_profile"))
    body="""<section class="login"><div class="card"><h1>💬 สมัครบัญชีแชท</h1><p>ระบบจำลองนี้ใช้ชื่อผู้ใช้เพียงอย่างเดียว ไม่มีรหัสผ่าน</p><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อผู้ใช้</label><input name="username" maxlength="32" required><button class="btn primary">ตกลง / เข้าใช้งาน</button></form></div></section>"""
    return page("สมัครบัญชีแชท",body)

@app.get("/chat/logout")
def chat_logout():
    session.pop("chat_user_id",None); return redirect(url_for("home"))

def chat_login():
    if request.method=="POST":
        require_csrf(); username=request.form.get("username","").strip()
        if len(username)<2 or len(username)>32:
            flash("กรุณาใส่ชื่อผู้ใช้ 2-32 ตัวอักษร","error")
        else:
            conn=db(); row=conn.execute("SELECT id FROM chat_users WHERE username=?",(username,)).fetchone(); conn.close()
            if row:
                session["chat_user_id"]=row["id"]
                flash("เข้าสู่บัญชีแชทแล้ว","success")
                return redirect(url_for("chat_profile"))
            flash("ไม่พบบัญชีนี้ กรุณาสมัครบัญชีแชทก่อน","error")
    body="""<section class="login"><div class="card"><h1>🔐 เข้าสู่ระบบแชท</h1><p>ใช้ชื่อผู้ใช้ที่สมัครไว้ ไม่ต้องสมัครใหม่ทุกครั้ง</p><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อผู้ใช้</label><input name="username" maxlength="32" autocomplete="username" required><button class="btn primary">เข้าสู่ระบบ</button></form><p style="margin-top:14px"><a class="btn" href="{{url_for('chat_register')}}">✨ ยังไม่มีบัญชี → สมัคร</a></p></div></section>"""
    return page("เข้าสู่ระบบแชท",body)

@app.route("/chat/profile",methods=["GET","POST"])
def chat_profile():
    if not require_chat_user(): return redirect(url_for("chat_register"))
    uid=session["chat_user_id"]; conn=db()
    if request.method=="POST":
        require_csrf(); display=request.form.get("display_name","").strip() or chat_profile_name(uid); bio=request.form.get("bio","").strip(); avatar=save_upload(request.files.get("avatar"),"chatavatar") if request.files.get("avatar") else ""
        if avatar: conn.execute("UPDATE chat_profiles SET display_name=?,bio=?,avatar_file=?,updated_at=? WHERE user_id=?",(display,bio,avatar,now(),uid))
        else: conn.execute("UPDATE chat_profiles SET display_name=?,bio=?,updated_at=? WHERE user_id=?",(display,bio,now(),uid))
        conn.commit(); flash("บันทึกโปรไฟล์แชทแล้ว","success")
    row=conn.execute("SELECT u.username,p.display_name,p.avatar_file,p.bio FROM chat_users u LEFT JOIN chat_profiles p ON p.user_id=u.id WHERE u.id=?",(uid,)).fetchone(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>👤 โปรไฟล์แชท</h1><a class="btn" href="{{url_for('chat_logout')}}">ออกจากบัญชีแชท</a></div><div class="card"><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}">{% if row.avatar_file %}<img class="avatar-large" src="{{url_for('uploaded_file',filename=row.avatar_file)}}">{% else %}<div class="avatar-large avatar-empty">👤</div>{% endif %}<label>ชื่อผู้ใช้</label><input value="{{row.username}}" disabled><label>ชื่อที่แสดง</label><input name="display_name" value="{{row.display_name or row.username}}" maxlength="50"><label>รายละเอียด</label><textarea name="bio" maxlength="300" placeholder="แนะนำตัวสั้น ๆ">{{row.bio}}</textarea><label>เปลี่ยนรูปโปรไฟล์</label><input type="file" name="avatar" accept="image/*"><button class="btn primary">บันทึกโปรไฟล์</button></form></div><div class="actions"><a class="btn" href="{{url_for('chat_friends')}}">👥 เพื่อน</a><a class="btn" href="{{url_for('my_chats')}}">💬 ประวัติแชท</a></div></section>"""
    return page("โปรไฟล์แชท",body,row=row)

@app.get("/chat/friends")
def chat_friends():
    if not require_chat_user(): return redirect(url_for("chat_register"))
    uid=session["chat_user_id"]; conn=db(); rows=conn.execute("SELECT u.id,u.username,p.display_name,p.avatar_file,p.bio FROM chat_friends f JOIN chat_users u ON u.id=f.friend_id LEFT JOIN chat_profiles p ON p.user_id=u.id WHERE f.user_id=? ORDER BY u.username",(uid,)).fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>👥 เพื่อนของฉัน</h1><a class="btn" href="{{url_for('chat_profile')}}">โปรไฟล์</a></div><div class="list">{% for x in rows %}<article class="item"><b>{{x.display_name or x.username}}</b> <small>@{{x.username}}</small><p>{{x.bio or 'ไม่มีรายละเอียด'}}</p><a class="btn primary" href="{{url_for('chat_profile_view',user_id=x.id)}}">ดูโปรไฟล์</a> <a class="btn" href="{{url_for('private_chat',user_id=x.id)}}">แชท</a></article>{% else %}<div class="empty">ยังไม่มีเพื่อน กดดูโปรไฟล์ผู้ใช้จากห้องแชทเพื่อเพิ่มเพื่อนได้</div>{% endfor %}</div></section>"""
    return page("เพื่อนแชท",body,rows=rows)

@app.get("/chat/profile/<int:user_id>")
def chat_profile_view(user_id):
    if not require_chat_user(): return redirect(url_for("chat_register"))
    uid=session["chat_user_id"]; conn=db(); row=conn.execute("SELECT u.id,u.username,p.display_name,p.avatar_file,p.bio FROM chat_users u LEFT JOIN chat_profiles p ON p.user_id=u.id WHERE u.id=?",(user_id,)).fetchone(); friend=bool(conn.execute("SELECT 1 FROM chat_friends WHERE user_id=? AND friend_id=?",(uid,user_id)).fetchone()) if row and uid!=user_id else False; conn.close()
    if not row: abort(404)
    body="""<section class="section"><div class="card">{% if row.avatar_file %}<img class="avatar-large" src="{{url_for('uploaded_file',filename=row.avatar_file)}}">{% else %}<div class="avatar-large avatar-empty">👤</div>{% endif %}<h1>{{row.display_name or row.username}}</h1><p>@{{row.username}}</p><p style="white-space:pre-wrap">{{row.bio or 'ไม่มีรายละเอียด'}}</p>{% if row.id != current_id %}<div class="actions">{% if not friend %}<form method="post" action="{{url_for('add_friend',user_id=row.id)}}"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn">➕ เพิ่มเพื่อน</button></form>{% else %}<span class="badge good">เป็นเพื่อนแล้ว</span>{% endif %}<a class="btn primary" href="{{url_for('private_chat',user_id=row.id)}}">💬 แชทส่วนตัว</a></div>{% endif %}</div></section>"""
    return page("โปรไฟล์ผู้ใช้",body,row=row,current_id=uid,friend=friend)

@app.post("/chat/profile/<int:user_id>/add-friend")
def add_friend(user_id):
    if not require_chat_user(): return redirect(url_for("chat_register"))
    require_csrf(); uid=session["chat_user_id"]
    if uid==user_id: return redirect(url_for("chat_profile"))
    conn=db(); exists=conn.execute("SELECT id FROM chat_users WHERE id=?",(user_id,)).fetchone()
    if exists:
        conn.execute("INSERT OR IGNORE INTO chat_friends(user_id,friend_id,created_at) VALUES(?,?,?)",(uid,user_id,now()))
        conn.execute("INSERT OR IGNORE INTO chat_friends(user_id,friend_id,created_at) VALUES(?,?,?)",(user_id,uid,now()))
        conn.commit(); flash("เพิ่มเพื่อนแล้ว","success")
    conn.close(); return redirect(url_for("chat_profile_view",user_id=user_id))

@app.get("/my-chats")
def my_chats():
    if not require_chat_user(): return redirect(url_for("chat_register"))
    a=actor_id(); conn=db(); rows=conn.execute("SELECT * FROM chats WHERE actor_a=? OR actor_b=? ORDER BY id DESC",(a,a)).fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>💬 แชทของฉัน / ประวัติแชท</h1><a class="btn" href="{{url_for('chat_profile')}}">โปรไฟล์แชท</a></div><div class="list">{% for x in rows %}<article class="item"><b>{{x.title}}</b> • {{x.closed and 'หยุดแล้ว' or 'กำลังคุย'}} <div class="actions"><a class="btn primary" href="{{url_for('chat_room',chat_id=x.id)}}">เปิด</a><form method="post" action="{{url_for('chat_delete',chat_id=x.id)}}" onsubmit="return confirm('ลบประวัติแชทนี้หรือไม่?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn bad">ลบ</button></form></div></article>{% else %}<div class="empty">ยังไม่มีแชท</div>{% endfor %}</div></section>"""
    return page("แชทของฉัน",body,rows=rows)

@app.get("/chat/temples")
def temple_chat_home():
    if not require_chat_user(): return redirect(url_for("chat_register"))
    body="""<section class="section"><div class="sectionhead"><h1>💬 แชทติดต่อ 4 วัด</h1><a class="btn" href="{{url_for('chat_profile')}}">โปรไฟล์แชท</a></div><p>เลือกวัดเพื่อเริ่มบทสนทนา</p><div class="grid">{% for t in temples %}<a class="card cardsmall" href="{{url_for('temple_chat',temple=t)}}"><h2>🏯 {{t}}</h2><span>เปิดแชท →</span></a>{% endfor %}</div></section>"""
    return page("แชท 4 วัด",body)

@app.route("/chat/temple/<path:temple>",methods=["GET","POST"])
def temple_chat(temple):
    if not require_chat_user(): return redirect(url_for("chat_register"))
    if temple not in TEMPLE_OPTIONS: abort(404)
    visitor=actor_id(); other="temple:"+temple
    cid=create_chat("temple","แชท "+temple,visitor,other,temple,chat_profile_name(session["chat_user_id"]))
    return redirect(url_for("chat_room",chat_id=cid))

@app.get("/chat/private/<int:user_id>")
def private_chat(user_id):
    if not require_chat_user(): return redirect(url_for("chat_register"))
    uid=session["chat_user_id"]
    if uid==user_id: return redirect(url_for("chat_profile"))
    conn=db(); row=conn.execute("SELECT id FROM chat_users WHERE id=?",(user_id,)).fetchone(); conn.close()
    if not row: abort(404)
    cid=create_chat("private", "แชทกับ "+chat_profile_name(user_id), "chatuser:"+str(uid), "chatuser:"+str(user_id), "", chat_profile_name(uid))
    return redirect(url_for("chat_room",chat_id=cid))

@app.route("/chat/<int:chat_id>",methods=["GET"])
def chat_room(chat_id):
    if not require_chat_user() and session.get("role") not in ("admin","temple_admin","vinaya"): return redirect(url_for("chat_register"))
    conn=db(); chat=conn.execute("SELECT * FROM chats WHERE id=?",(chat_id,)).fetchone(); conn.close()
    if not chat_access(chat): abort(403)
    can_stop=(actor_id() in (chat["actor_a"],chat["actor_b"])) or session.get("role") in ("admin","temple_admin")
    body="""<section class="section"><div class="sectionhead"><h1>💬 {{chat.title}}</h1><button class="btn" onclick="reloadChat()">↻ รี Chat</button></div><div class="card" id="messages" style="max-height:55vh;overflow:auto"></div><div class="card"><form id="chatForm" class="form" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><textarea name="message" placeholder="พิมพ์ข้อความ"></textarea><label>รูปภาพ</label><input type="file" name="image" accept="image/*"><label>เสียง</label><input type="file" name="audio" accept="audio/*"><button class="btn" type="button" id="record">🎙️ อัดเสียง</button><button class="btn primary">ส่งข้อความ</button></form>{% if can_stop %}<button class="btn bad" onclick="stopChat()">หยุดแชท</button>{% endif %}</div></section><script>
function esc(v){return String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[c]))} async function load(){let r=await fetch('/chat/api/{{chat.id}}',{cache:'no-store'});if(!r.ok)return;let d=await r.json();document.getElementById('messages').innerHTML=d.messages.map(x=>`<div class="item"><b>${x.profile_url?`<a href="${esc(x.profile_url)}">${esc(x.sender_name||x.sender)}</a>`:esc(x.sender_name||x.sender)}</b><small> ${esc(x.created_at)}</small><p>${esc(x.message||'')}</p>${x.image_file?`<img class="preview" src="/uploads/${encodeURIComponent(x.image_file)}">`:''}${x.audio_file?`<audio controls src="/uploads/${encodeURIComponent(x.audio_file)}"></audio>`:''}</div>`).join('');document.getElementById('messages').scrollTop=document.getElementById('messages').scrollHeight}
async function reloadChat(){await load()} setInterval(load,500); load();
document.getElementById('chatForm').onsubmit=async(e)=>{e.preventDefault();let f=new FormData(e.target);let r=await fetch('/chat/{{chat.id}}/send',{method:'POST',body:f});if(r.ok){e.target.reset();load()}}
let recorder,parts=[];document.getElementById('record').onclick=async()=>{if(recorder&&recorder.state==='recording'){recorder.stop();return}let stream=await navigator.mediaDevices.getUserMedia({audio:true});recorder=new MediaRecorder(stream);parts=[];recorder.ondataavailable=e=>parts.push(e.data);recorder.onstop=async()=>{let blob=new Blob(parts,{type:'audio/webm'});let f=new FormData();f.append('_csrf','{{csrf_token()}}');f.append('audio',blob,'voice.webm');await fetch('/chat/{{chat.id}}/send',{method:'POST',body:f});stream.getTracks().forEach(t=>t.stop());load();document.getElementById('record').textContent='🎙️ อัดเสียง'};recorder.start();document.getElementById('record').textContent='⏹️ หยุดอัดเสียง'};
async function stopChat(){if(confirm('หยุดแชทจริงหรือไม่? ระบบจะลบห้องและข้อความทันที')){await fetch('/chat/{{chat.id}}/stop',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'_csrf={{csrf_token()}}'});location.href='/my-chats'}}
</script>"""
    return page("แชท",body,chat=chat,can_stop=can_stop)

@app.get("/chat/api/<int:chat_id>")
def chat_api(chat_id):
    if not require_chat_user() and session.get("role") not in ("admin","temple_admin","vinaya"): return {"error":"login_required"},401
    conn=db(); chat=conn.execute("SELECT * FROM chats WHERE id=?",(chat_id,)).fetchone()
    if not chat_access(chat): conn.close(); return {"error":"forbidden"},403
    rows=conn.execute("SELECT sender,sender_name,message,image_file,audio_file,created_at FROM chat_messages WHERE chat_id=? ORDER BY id",(chat_id,)).fetchall(); out=[]
    for x in rows:
        d=dict(x); d["profile_url"]=""
        if str(x["sender"]).startswith("chatuser:"):
            try: uid=int(str(x["sender"]).split(":",1)[1]); d["profile_url"]=url_for("chat_profile_view",user_id=uid)
            except Exception: pass
        out.append(d)
    conn.close(); return {"messages":out}

@app.post("/chat/<int:chat_id>/send")
def chat_send(chat_id):
    if not require_chat_user() and session.get("role") not in ("admin","temple_admin","vinaya"): return {"error":"login_required"},401
    require_csrf(); conn=db(); chat=conn.execute("SELECT * FROM chats WHERE id=?",(chat_id,)).fetchone()
    if not chat_access(chat): conn.close(); return {"error":"forbidden"},403
    msg=request.form.get("message","").strip(); image=""; audio=""
    try:
        if request.files.get("image"): image=save_upload(request.files["image"],"chatimg")
        if request.files.get("audio"):
            f=request.files["audio"]; safe_audio=secure_filename(f.filename); ext=safe_audio.rsplit('.',1)[-1].lower() if '.' in safe_audio else 'webm'
            if ext not in {"webm","ogg","mp3","wav","m4a","aac"}: raise ValueError("รองรับเสียง WEBM, OGG, MP3, WAV, M4A และ AAC")
            audio=f"chataudio_{secrets.token_hex(8)}.{ext}"; f.save(UPLOAD_DIR/audio)
    except ValueError as e: conn.close(); return {"error":str(e)},400
    if not msg and not image and not audio: conn.close(); return {"error":"empty"},400
    conn.execute("INSERT INTO chat_messages(chat_id,sender,sender_name,message,image_file,audio_file,created_at) VALUES(?,?,?,?,?,?,?)",(chat_id,actor_id(),actor_name(),msg,image,audio,now())); conn.commit(); conn.close(); return {"ok":True}

@app.post("/chat/<int:chat_id>/stop")
def chat_stop(chat_id):
    if not require_chat_user() and session.get("role") not in ("admin","temple_admin","vinaya"): return {"error":"login_required"},401
    require_csrf(); conn=db(); chat=conn.execute("SELECT * FROM chats WHERE id=?",(chat_id,)).fetchone()
    if not chat_access(chat): conn.close(); return {"error":"forbidden"},403
    if actor_id() not in (chat["actor_a"],chat["actor_b"]) and session.get("role") not in ("admin","temple_admin"):
        conn.close(); return {"error":"forbidden"},403
    conn.execute("DELETE FROM chats WHERE id=?",(chat_id,)); conn.commit(); conn.close(); return {"ok":True}

@app.post("/chat/<int:chat_id>/delete")
def chat_delete(chat_id):
    if not require_chat_user(): return redirect(url_for("chat_register"))
    require_csrf(); a=actor_id(); conn=db(); chat=conn.execute("SELECT * FROM chats WHERE id=?",(chat_id,)).fetchone()
    if chat and a in (chat["actor_a"],chat["actor_b"]):
        conn.execute("DELETE FROM chats WHERE id=?",(chat_id,)); conn.commit()
    conn.close(); return redirect(url_for("my_chats"))

@app.route("/invitation",methods=["GET","POST"])
def invitation():
    if request.method=="POST" and not require_chat_user():
        flash("ต้องสมัครบัญชีแชทก่อนจึงจะส่งคำขอที่เปิดห้องแชทได้","error")
        return redirect(url_for("chat_register"))
    if request.method=="POST":
        require_csrf(); name=request.form.get("name","").strip(); temple=request.form.get("temple",""); event=request.form.get("event_type",""); date=request.form.get("event_date",""); time=request.form.get("event_time",""); count=int(request.form.get("monk_count",1) or 1); details=request.form.get("details","").strip()
        if not name or temple not in TEMPLE_OPTIONS or event not in EVENT_TYPES or not date or not time: flash("กรอกข้อมูลให้ครบ","error")
        else:
            conn=db(); conn.execute("INSERT INTO invitations(contact_name,temple,event_type,event_date,event_time,monk_count,details,visitor_actor,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(name,temple,event,date,time,count,details,actor_id(),now())); iid=conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]; conn.commit(); conn.close(); notify_admin("invitation","🙏 มีคำขอกิจนิมนต์ใหม่",f"{name} • {temple} • {event} • {date} {time} • {count} รูป",iid); flash("ส่งคำขอกิจนิมนต์แล้ว","success"); return redirect(url_for("invitation"))
    body="""<section class="section"><h1>🙏 ติดต่อกิจนิมนต์</h1><div class="card"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อผู้ติดต่อ</label><input name="name" required><label>วัด</label><select name="temple">{% for t in temples %}<option>{{t}}</option>{% endfor %}</select><label>งาน</label><select name="event_type">{% for x in event_types %}<option>{{x}}</option>{% endfor %}</select><label>วัน</label><input name="event_date" type="date" required><label>เวลา</label><input name="event_time" type="time" required><label>จำนวนพระ</label><input name="monk_count" type="number" min="1" value="1"><label>รายละเอียดเพิ่มเติม</label><textarea name="details"></textarea><button class="btn primary">ส่งคำขอ</button></form></div></section>"""
    return page("กิจนิมนต์",body,event_types=EVENT_TYPES)

@app.route("/temple/invitations",methods=["GET","POST"])
@temple_admin_required
def temple_invitations():
    conn=db(); me=conn.execute("SELECT * FROM temple_admins WHERE id=?",(session["user_id"],)).fetchone()
    if request.method=="POST":
        require_csrf(); iid=int(request.form.get("id")); action=request.form.get("action"); row=conn.execute("SELECT * FROM invitations WHERE id=? AND temple=? AND status='pending'",(iid,me["temple"])).fetchone()
        if row:
            if action=="accept":
                cid=create_chat("invitation","กิจนิมนต์ #"+str(iid),row["visitor_actor"],"temple:"+me["temple"],me["temple"],row["contact_name"])
                conn.execute("UPDATE invitations SET status='accepted',chat_id=? WHERE id=?",(cid,iid))
            else: conn.execute("UPDATE invitations SET status='rejected' WHERE id=?",(iid,))
            conn.commit()
        conn.close(); return redirect(url_for("temple_invitations"))
    rows=conn.execute("SELECT * FROM invitations WHERE temple=? ORDER BY id DESC",(me["temple"],)).fetchall(); conn.close()
    body="""<section class="section"><h1>🙏 กิจนิมนต์ของ {{me.temple}}</h1><div class="list">{% for x in rows %}<article class="item"><b>{{x.contact_name}}</b><p>{{x.event_type}} • {{x.event_date}} {{x.event_time}} • {{x.monk_count}} รูป</p><p>{{x.details}}</p><span class="badge">{{x.status}}</span>{% if x.chat_id %}<a class="btn" href="{{url_for('chat_room',chat_id=x.chat_id)}}">เปิดแชท</a>{% elif x.status=='pending' %}<form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="accept">รับงาน</button><button class="btn bad" name="action" value="reject">ไม่รับ</button></form>{% endif %}</article>{% else %}<div class="empty">ไม่มีคำขอกิจนิมนต์</div>{% endfor %}</div></section>"""
    return page("กิจนิมนต์วัด",body,rows=rows,me=me)

@app.route("/admin/invitations",methods=["GET","POST"])
@admin_required
def admin_invitations():
    conn=db()
    if request.method=="POST":
        require_csrf(); rid=int(request.form.get("id")); action=request.form.get("action"); row=conn.execute("SELECT * FROM invitations WHERE id=?",(rid,)).fetchone()
        if row and action=="delete": conn.execute("DELETE FROM invitations WHERE id=?",(rid,))
        conn.commit(); conn.close(); return redirect(url_for("admin_invitations"))
    rows=conn.execute("SELECT * FROM invitations ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🙏 คำขอกิจนิมนต์</h1><div class="list">{% for x in rows %}<article class="item"><b>{{x.contact_name}}</b> → {{x.temple}}<p>{{x.event_type}} • {{x.event_date}} {{x.event_time}} • {{x.monk_count}} รูป</p><p>{{x.details}}</p><span class="badge">{{x.status}}</span><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad" name="action" value="delete">ลบ</button></form></article>{% else %}<div class="empty">ไม่มีคำขอ</div>{% endfor %}</div></section>"""
    return page("กิจนิมนต์ Admin",body,rows=rows)

@app.route("/complaint",methods=["GET","POST"])
def complaint():
    if request.method=="POST" and not require_chat_user():
        flash("ต้องสมัครบัญชีแชทก่อนจึงจะส่งเรื่องที่เปิดห้องแชทได้","error")
        return redirect(url_for("chat_register"))
    if request.method=="POST":
        require_csrf(); name=request.form.get("name","").strip(); category=request.form.get("category",""); subject=request.form.get("subject","").strip(); details=request.form.get("details","").strip(); img=""
        try: img=save_upload(request.files.get("image"),"complaint")
        except ValueError as e: flash(str(e),"error")
        else:
            if name and category in ("ติดต่อทั่วไป","ติดต่อแจ้งพฤติกรรมพระสงฆ์") and subject and details:
                conn=db(); conn.execute("INSERT INTO complaints(name,category,subject,details,image_file,visitor_actor,created_at) VALUES(?,?,?,?,?,?,?)",(name,category,subject,details,img,actor_id(),now())); cid=conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]; conn.commit(); conn.close(); notify_admin("complaint","📩 มีเรื่องติดต่อ/ร้องเรียนใหม่",f"{name} • {category} • {subject}",cid); flash("ส่งเรื่องให้ Admin แล้ว","success"); return redirect(url_for("complaint"))
            flash("กรอกข้อมูลให้ครบ","error")
    body="""<section class="section"><h1>📩 ติดต่อร้องเรียน</h1><div class="card"><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อ</label><input name="name" required><label>ประเภท</label><select name="category"><option>ติดต่อทั่วไป</option><option>ติดต่อแจ้งพฤติกรรมพระสงฆ์</option></select><label>เรื่อง</label><input name="subject" required><label>รายละเอียด</label><textarea name="details" required></textarea><label>หลักฐานรูปภาพ</label><input type="file" name="image" accept="image/*"><button class="btn primary">ส่งเรื่อง</button></form></div></section>"""
    return page("ติดต่อร้องเรียน",body)

@app.route("/admin/complaints",methods=["GET","POST"])
@admin_required
def admin_complaints():
    conn=db()
    if request.method=="POST":
        require_csrf(); rid=int(request.form.get("id")); action=request.form.get("action"); row=conn.execute("SELECT * FROM complaints WHERE id=?",(rid,)).fetchone()
        if row:
            if action=="reject": conn.execute("UPDATE complaints SET status='rejected' WHERE id=?",(rid,))
            elif action=="accept":
                visitor=row["visitor_actor"] or ("visitor:"+secrets.token_urlsafe(8)); cid=create_chat("complaint","ติดต่อร้องเรียน #"+str(rid),visitor,"admin:"+ADMIN_USER,"",row["name"]); conn.execute("UPDATE complaints SET status='accepted',chat_id=? WHERE id=?",(cid,rid))
        conn.commit(); conn.close(); return redirect(url_for("admin_complaints"))
    rows=conn.execute("SELECT * FROM complaints ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>📩 ร้องเรียน/ติดต่อ</h1><div class="list">{% for x in rows %}<article class="item"><h3>{{x.name}} • {{x.category}}</h3><p><b>{{x.subject}}</b></p><p style="white-space:pre-wrap">{{x.details}}</p>{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<span class="badge">{{x.status}}</span>{% if x.chat_id %}<a class="btn" href="{{url_for('chat_room',chat_id=x.chat_id)}}">เปิดแชท</a>{% endif %}<form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="accept">รับเรื่อง</button><button class="btn bad" name="action" value="reject">ไม่รับเรื่อง</button></form></article>{% else %}<div class="empty">ไม่มีเรื่อง</div>{% endfor %}</div></section>"""
    return page("คำร้องเรียน",body,rows=rows)

@app.route("/vinaya/login",methods=["GET","POST"])
def vinaya_login():
    if request.method=="POST":
        require_csrf(); u=request.form.get("username",""); p=request.form.get("password",""); conn=db(); r=conn.execute("SELECT * FROM vinaya_officers WHERE username=?",(u,)).fetchone(); conn.close()
        if r and r["enabled"] and check_password_hash(r["password_hash"],p):
            banned=security_status("vinaya",r["id"])
            if banned: return white_ban_page(banned)
            session.clear(); session["role"]="vinaya"; session["user_id"]=r["id"]; session["vinaya_id"]=r["id"]; session["csrf"]=secrets.token_urlsafe(24); return redirect(url_for("vinaya_home"))
        flash("บัญชีไม่มีสิทธิ์ใช้งานหรือข้อมูลไม่ถูกต้อง","error")
    body="""<section class="login"><div class="card"><h1>🛡️ พระวินยาธิการ</h1><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input name="username" placeholder="ชื่อ" required><input name="password" type="password" placeholder="รหัส" required><button class="btn primary">เข้าสู่ระบบ</button></form></div></section>"""
    return page("พระวินยาธิการ",body)

@app.get("/vinaya")
def vinaya_home():
    if session.get("role")!="vinaya": return redirect(url_for("vinaya_login"))
    conn=db(); r=conn.execute("SELECT enabled,content_delete_enabled FROM vinaya_officers WHERE id=?",(session.get("vinaya_id"),)).fetchone(); chats=conn.execute("SELECT * FROM chats WHERE closed=0 ORDER BY id DESC").fetchall(); audit_rows=conn.execute("SELECT * FROM audit_logs WHERE actor_role IN ('temple_admin','preceptor','employee') ORDER BY id DESC LIMIT 300").fetchall(); conn.close()
    if not r or not r["enabled"]: session.clear(); return redirect(url_for("vinaya_login"))
    body="""<section class="section"><h1>🛡️ ระบบตรวจสอบพระวินยาธิการ</h1><p>เมื่อ Admin อนุญาต จะเห็นแชทที่ยังไม่ปิด รวมถึงแชทส่วนตัวตามสิทธิ์ของระบบจำลอง</p>{% if r.content_delete_enabled %}<div class="card"><h2>📺 ตรวจเนื้อหาวิดีโอ/รูป</h2><p>Admin เปิดสิทธิ์ลบเนื้อหาให้บัญชีนี้แล้ว</p><a class="btn primary" href="{{url_for('social_moderation')}}">เปิดระบบตรวจเนื้อหา</a></div>{% else %}<div class="card"><p>สถานะเนื้อหา: ดูได้อย่างเดียว เพราะ Admin ยังไม่เปิดสิทธิ์ลบ</p></div>{% endif %}<div class="list">{% for x in chats %}<article class="item"><b>{{x.title}}</b> • {{x.created_at}} <a class="btn" href="{{url_for('chat_room',chat_id=x.id)}}">เปิดดู</a></article>{% else %}<div class="empty">ไม่มีแชท</div>{% endfor %}</div></section><section class="section"><h2>📋 ประวัติการใช้งานที่ได้รับอนุญาต</h2><p class="muted">แสดงเฉพาะการทำงานของเจ้าอาวาส/ผู้ดูแลวัด พระอุปัชฌาย์ และพนักงาน ไม่รวมการทำงานของ Admin</p><div class="list">{% for x in audit_rows %}<article class="item"><b>{{x.actor_name}}</b> • {{x.actor_role}}<p>{{x.action}} • {{x.endpoint}} • {{x.method}}</p><small>{{x.created_at}}</small></article>{% else %}<div class="empty">ยังไม่มีประวัติการใช้งาน</div>{% endfor %}</div></section>"""
    return page("ตรวจสอบพระวินยาธิการ",body,chats=chats,r=r,audit_rows=audit_rows)

@app.get("/vinaya/logout")
def vinaya_logout(): session.clear(); return redirect(url_for("home"))

@app.route("/admin/vinaya",methods=["GET","POST"])
@admin_required
def admin_vinaya():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="add":
            try: conn.execute("INSERT INTO vinaya_officers(username,password_hash,royal_name,region,enabled,created_at) VALUES(?,?,?,?,0,?)",(request.form["username"],generate_password_hash(request.form["password"]),request.form["royal_name"],request.form["region"],now()))
            except sqlite3.IntegrityError: flash("ชื่อผู้ใช้นี้มีอยู่แล้ว","error")
        elif action=="toggle": conn.execute("UPDATE vinaya_officers SET enabled=? WHERE id=?",(int(request.form.get("enabled")=='1'),request.form["id"]))
        elif action=="toggle_content": conn.execute("UPDATE vinaya_officers SET content_delete_enabled=? WHERE id=?",(int(request.form.get("enabled")=='1'),request.form["id"]))
        elif action=="delete": conn.execute("DELETE FROM vinaya_officers WHERE id=?",(request.form["id"],))
        conn.commit(); conn.close(); return redirect(url_for("admin_vinaya"))
    rows=conn.execute("SELECT * FROM vinaya_officers ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🛡️ ระบบพระวินยาธิการ</h1><div class="card"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add"><input name="username" placeholder="ชื่อ" required><input name="password" type="password" placeholder="รหัส" required><input name="royal_name" placeholder="ชื่อราชทินนาม" required><select name="region"><option>ภาค 1 มหานิกาย</option><option>ภาค 2 ธรรมยุต</option></select><button class="btn primary">เพิ่มบัญชี</button></form></div><div class="list">{% for x in rows %}<article class="item"><b>{{x.royal_name}}</b> • {{x.region}} • {{x.username}} • <span class="badge">{{'อนุญาตเข้าระบบ' if x.enabled else 'ไม่อนุญาตเข้าระบบ'}}</span> <span class="badge">{{'ลบเนื้อหาได้' if x.content_delete_enabled else 'ดูอย่างเดียว'}}</span><form method="post" style="display:inline"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="enabled" value="{{0 if x.enabled else 1}}"><button class="btn">{{'ไม่อนุญาต' if x.enabled else 'อนุญาต'}}</button></form><form method="post" style="display:inline"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="action" value="toggle_content"><input type="hidden" name="enabled" value="{{0 if x.content_delete_enabled else 1}}"><button class="btn warn">{{'ปิดสิทธิลบเนื้อหา' if x.content_delete_enabled else 'อนุญาตลบเนื้อหา'}}</button></form><a class="btn" href="{{url_for('social_moderation')}}">ตรวจวิดีโอ</a><form method="post" style="display:inline"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="action" value="delete"><button class="btn bad">ลบ</button></form></article>{% endfor %}</div></section>"""
    return page("จัดการพระวินยาธิการ",body,rows=rows)

@app.route("/admin/deaths",methods=["GET","POST"])
@admin_required
def admin_deaths():
    conn=db()
    if request.method=="POST":
        require_csrf(); rid=int(request.form.get("id")); action=request.form.get("action"); row=conn.execute("SELECT * FROM death_requests WHERE id=? AND status='pending'",(rid,)).fetchone()
        if row:
            if action=="approve": conn.execute("UPDATE death_requests SET status='approved',decided_at=? WHERE id=?",(now(),rid)); conn.execute("UPDATE temples SET status='มรณภาพ' WHERE id=?",(row["temple_id"],))
            else: conn.execute("UPDATE death_requests SET status='rejected',decided_at=? WHERE id=?",(now(),rid))
        conn.commit(); conn.close(); return redirect(url_for("admin_deaths"))
    rows=conn.execute("SELECT * FROM death_requests ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🕯️ อนุมัติมรณภาพ</h1><div class="list">{% for x in rows %}<article class="item"><b>{{x.person_type or 'พระ'}} {{x.name}}</b> • {{x.temple}} • <span class="badge">{{x.status}}</span>{% if x.status=='pending' %}<form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn good" name="action" value="approve">อนุมัติมรณภาพ</button><button class="btn bad" name="action" value="reject">ไม่อนุมัติ</button></form>{% endif %}</article>{% else %}<div class="empty">ไม่มีคำขอ</div>{% endfor %}</div></section>"""
    return page("อนุมัติมรณภาพ",body,rows=rows)

@app.route("/temple/death",methods=["GET","POST"])
@temple_admin_required
def temple_death():
    conn=db(); me=conn.execute("SELECT * FROM temple_admins WHERE id=?",(session["user_id"],)).fetchone()
    if request.method=="POST":
        require_csrf(); tid=int(request.form.get("temple_id")); row=conn.execute("SELECT * FROM temples WHERE id=? AND temple=? AND status!='มรณภาพ'",(tid,me["temple"])).fetchone()
        if row: conn.execute("INSERT INTO death_requests(temple_id,temple,name,created_at) VALUES(?,?,?,?)",(tid,me["temple"],row["name"],now())); conn.commit(); flash("ส่งคำขออนุมัติมรณภาพให้ Admin แล้ว","success")
        conn.close(); return redirect(url_for("temple_death"))
    rows=conn.execute("SELECT * FROM temples WHERE temple=? AND status!='มรณภาพ' ORDER BY id DESC",(me["temple"],)).fetchall(); conn.close()
    body="""<section class="section"><h1>🕯️ บันทึกมรณภาพ</h1><div class="list">{% for x in rows %}<article class="item"><b>{{x.person_type or 'พระ'}} {{x.name}}</b> • {{x.status}}<form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="temple_id" value="{{x.id}}"><button class="btn bad">แจ้งมรณภาพ</button></form></article>{% endfor %}</div></section>"""
    return page("บันทึกมรณภาพ",body,rows=rows)

@app.route("/admin/documents",methods=["GET","POST"])
@admin_required
def admin_documents():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); did=int(request.form.get("id",0)); img=""
        if action=="add": img=save_upload(request.files.get("image"),"doc"); conn.execute("INSERT INTO documents(title,image_file,created_at) VALUES(?,?,?)",(request.form["title"],img,now()))
        elif action=="delete": conn.execute("DELETE FROM documents WHERE id=?",(did,))
        elif action=="edit":
            img=save_upload(request.files.get("image"),"doc")
            if img: conn.execute("UPDATE documents SET title=?,image_file=? WHERE id=?",(request.form["title"],img,did))
            else: conn.execute("UPDATE documents SET title=? WHERE id=?",(request.form["title"],did))
        conn.commit(); conn.close(); return redirect(url_for("admin_documents"))
    rows=conn.execute("SELECT * FROM documents ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>📜 เก็บเอกสารตราตั้ง</h1><div class="card"><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add"><label>หัวเรื่อง</label><input name="title" required><label>รูปเอกสาร</label><input type="file" name="image" accept="image/*" required><button class="btn primary">บันทึก</button></form></div><div class="list">{% for x in rows %}<article class="item"><b>{{x.title}}</b>{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<button class="btn" onclick="document.getElementById('d{{x.id}}').style.display='block'">แก้ไข</button><form method="post" style="display:inline"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form><div id="d{{x.id}}" class="card" style="display:none"><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="edit"><input type="hidden" name="id" value="{{x.id}}"><input name="title" value="{{x.title}}"><input type="file" name="image" accept="image/*"><button class="btn primary">บันทึก</button></form></div></article>{% endfor %}</div></section>"""
    return page("เอกสารตราตั้ง",body,rows=rows)

@app.route("/announcements")
def announcements():
    conn=db(); general=conn.execute("SELECT * FROM system_announcements WHERE is_open=1 AND kind='general' ORDER BY id DESC").fetchall(); urgent=conn.execute("SELECT * FROM system_announcements WHERE is_open=1 AND kind='urgent' ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>📢 ประกาศ</h1><a class="btn" href="{{url_for('home')}}">🏯 หน้าแรก</a></div><div class="card"><h2>🚨 ประกาศเร่งด่วน</h2>{% for x in urgent %}<article class="item" style="border-left:5px solid #d00"><h3>{{x.title}}</h3><p style="white-space:pre-wrap">{{x.content}}</p>{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<small>{{x.created_at}}</small></article>{% else %}<div class="empty">ไม่มีประกาศเร่งด่วน</div>{% endfor %}</div><div class="card"><h2>📣 ประกาศทั่วไป</h2>{% for x in general %}<article class="item"><h3>{{x.title}}</h3><p style="white-space:pre-wrap">{{x.content}}</p>{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<small>{{x.created_at}}</small></article>{% else %}<div class="empty">ยังไม่มีประกาศทั่วไป</div>{% endfor %}</div></section>"""
    return page("ประกาศ",body,general=general,urgent=urgent)

@app.route("/admin/system-announcements",methods=["GET","POST"])
@admin_required
def admin_system_announcements():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); aid=int(request.form.get("id",0))
        if action=="add":
            kind=request.form.get("kind","general"); title=request.form.get("title","").strip(); content=request.form.get("content","").strip(); img=save_upload(request.files.get("image"),"system_announce") if request.files.get("image") else ""
            if kind not in ("general","urgent","maintenance"): kind="general"
            if not title or not content or (kind=="urgent" and not img): flash("กรุณากรอกข้อมูลให้ครบ และประกาศเร่งด่วนต้องมีรูปภาพ","error")
            else:
                store_kind="general" if kind=="maintenance" else kind
                conn.execute("INSERT INTO system_announcements(kind,title,content,image_file,created_at,is_open) VALUES(?,?,?,?,?,1)",(store_kind,title,content,img,now())); conn.commit(); flash("เพิ่มประกาศแล้ว","success")
        elif action=="toggle": conn.execute("UPDATE system_announcements SET is_open=? WHERE id=?",(int(request.form.get("open")=="1"),aid)); conn.commit()
        elif action=="delete": conn.execute("DELETE FROM system_announcements WHERE id=?",(aid,)); conn.commit()
        conn.close(); return redirect(url_for("admin_system_announcements"))
    rows=conn.execute("SELECT * FROM system_announcements ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>📢 ระบบประกาศข่าวสาร</h1></div><div class="card"><h2>➕ สร้างประกาศ</h2><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add"><select name="kind"><option value="general">ประกาศข่าวสารทั่วไป</option><option value="urgent">ประกาศเร่งด่วน</option><option value="maintenance">ประกาศปรับปรุง</option></select><input name="title" placeholder="หัวเรื่อง" required><textarea name="content" placeholder="เนื้อหาของประกาศ" required></textarea><label>รูปภาพประกาศ (ทั่วไปไม่บังคับ / เร่งด่วนต้องใส่)</label><input type="file" name="image" accept="image/*"><button class="btn primary">📢 ส่งประกาศ</button></form></div><div class="list">{% for x in rows %}<article class="item"><h3>{{ '🚨 ประกาศเร่งด่วน' if x.kind=='urgent' else '📣 ประกาศทั่วไป' }}</h3><b>{{x.title}}</b><p style="white-space:pre-wrap">{{x.content}}</p>{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<small>{{x.created_at}} • {{'เปิด' if x.is_open else 'ปิด'}}</small><div class="actions"><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="open" value="{{0 if x.is_open else 1}}"><button class="btn">{{'ปิดประกาศ' if x.is_open else 'เปิดประกาศ'}}</button></form><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form></div></article>{% else %}<div class="empty">ยังไม่มีประกาศ</div>{% endfor %}</div></section>"""
    return page("ระบบประกาศข่าวสาร",body,rows=rows)

@app.route("/admin/announcement",methods=["GET","POST"])
@admin_required
def admin_announcement():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); aid=int(request.form.get("id",0))
        if action=="add": img=save_upload(request.files.get("image"),"announce"); conn.execute("INSERT INTO announcements(image_file,is_open,created_at) VALUES(?,?,?)",(img,1,now()))
        elif action=="toggle": conn.execute("UPDATE announcements SET is_open=? WHERE id=?",(int(request.form.get("open")=='1'),aid))
        elif action=="delete": conn.execute("DELETE FROM announcements WHERE id=?",(aid,))
        conn.commit(); conn.close(); return redirect(url_for("admin_announcement"))
    rows=conn.execute("SELECT * FROM announcements ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>📣 ประกาศหรือโฆษณา</h1><div class="card"><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add"><input type="file" name="image" accept="image/*" required><button class="btn primary">เพิ่มประกาศ</button></form></div><div class="list">{% for x in rows %}<article class="item"><img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}"><p>สถานะ: {{'เปิด' if x.is_open else 'ปิด'}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="id" value="{{x.id}}"><input type="hidden" name="open" value="{{0 if x.is_open else 1}}"><button class="btn">{{'ปิด' if x.is_open else 'เปิด'}}</button></form><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form></article>{% endfor %}</div></section>"""
    return page("ประกาศ",body,rows=rows)

@app.route("/blessing",methods=["GET","POST"])
def blessing():
    conn=db(); setting=conn.execute("SELECT * FROM blessings WHERE id=1").fetchone()
    if request.method=="POST":
        require_csrf(); name=request.form.get("name","").strip(); msg=request.form.get("message","").strip(); monk=conn.execute("SELECT id FROM temples WHERE name=? AND status!='มรณภาพ' LIMIT 1",(name,)).fetchone()
        if monk: flash("พระที่มีชื่ออยู่ในทะเบียนวัดไม่สามารถลงนามถวายพระพรในระบบนี้ได้","error")
        elif not setting["is_open"]: flash("ยังไม่เปิดให้ลงนาม","error")
        elif name and msg: conn.execute("INSERT INTO blessing_entries(name,message,created_at) VALUES(?,?,?)",(name,msg,now())); conn.commit(); flash("ลงนามเรียบร้อยแล้ว","success")
        conn.close(); return redirect(url_for("blessing"))
    conn.close()
    body="""<section class="section"><h1>🌼 ลงทะเบียนถวายพระพร</h1>{% if not setting.is_open %}<div class="card">ยังไม่เปิดให้ลงนามถวายพระพร</div>{% else %}<div class="card"><h2>{{setting.occasion}}</h2><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input name="name" placeholder="ชื่อ" required><label>ถ้อยความถวายพระพร</label><select name="message"><option>ขอพระองค์ทรงพระเจริญ</option><option>ขอพระองค์ทรงมีพระพลานามัยสมบูรณ์แข็งแรง</option><option>ขอพระองค์ทรงพระเกษมสำราญและทรงพระเจริญยิ่งยืนนาน</option></select><button class="btn primary">ลงนามถวายพระพร</button></form></div>{% endif %}</section>"""
    return page("ถวายพระพร",body,setting=setting)

@app.route("/admin/blessing",methods=["GET","POST"])
@admin_required
def admin_blessing():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="toggle": conn.execute("UPDATE blessings SET is_open=?,occasion=? WHERE id=1",(int(request.form.get("open")=='1'),request.form.get("occasion","")))
        elif action=="delete": conn.execute("DELETE FROM blessing_entries WHERE id=?",(request.form.get("id"),))
        conn.commit(); conn.close(); return redirect(url_for("admin_blessing"))
    setting=conn.execute("SELECT * FROM blessings WHERE id=1").fetchone(); rows=conn.execute("SELECT * FROM blessing_entries ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>🌼 จัดการถวายพระพร</h1><div class="card"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="toggle"><input name="occasion" value="{{setting.occasion}}" placeholder="วันสำคัญ/โอกาส"><input type="hidden" name="open" value="{{0 if setting.is_open else 1}}"><button class="btn primary">{{'ปิดการลงนาม' if setting.is_open else 'เปิดการลงนาม'}}</button></form></div><div class="list">{% for x in rows %}<article class="item"><b>{{x.name}}</b><p>{{x.message}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form></article>{% endfor %}</div></section>"""
    return page("จัดการถวายพระพร",body,setting=setting,rows=rows)

@app.route("/suggestion",methods=["GET","POST"])
def suggestion():
    if request.method=="POST":
        require_csrf(); name=request.form.get("name","").strip(); text=request.form.get("suggestion","").strip();
        if name and text:
            conn=db(); conn.execute("INSERT INTO suggestions(name,suggestion,created_at) VALUES(?,?,?)",(name,text,now())); conn.commit(); conn.close(); flash("ส่งข้อเสนอให้ Admin แล้ว","success"); return redirect(url_for("suggestion"))
    body="""<section class="section"><h1>💡 เสนอแนะ</h1><div class="card"><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input name="name" placeholder="ชื่อ" required><textarea name="suggestion" placeholder="สิ่งที่จะเสนอ" required></textarea><button class="btn primary">ส่งข้อเสนอ</button></form></div></section>"""
    return page("เสนอแนะ",body)

@app.route("/admin/suggestions",methods=["GET","POST"])
@admin_required
def admin_suggestions():
    conn=db()
    if request.method=="POST": require_csrf(); conn.execute("DELETE FROM suggestions WHERE id=?",(request.form.get("id"),)); conn.commit(); conn.close(); return redirect(url_for("admin_suggestions"))
    rows=conn.execute("SELECT * FROM suggestions ORDER BY id DESC").fetchall(); conn.close()
    body="""<section class="section"><h1>💡 คำขอเสนอ</h1><div class="list">{% for x in rows %}<article class="item"><b>{{x.name}}</b><p style="white-space:pre-wrap">{{x.suggestion}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form></article>{% else %}<div class="empty">ไม่มีข้อเสนอ</div>{% endfor %}</div></section>"""
    return page("คำขอเสนอ",body,rows=rows)


# ============================================================
# ============================================================
# Short-video social system (simulation)
# ============================================================

SOCIAL_MAX_VIDEO_SECONDS = 180

SOCIAL_NAV = '''<div class="social-nav"><a href="{{url_for('social_home')}}" class="{{'active' if tab=='feed' else ''}}">🏠<span>วิดีโอ</span></a><a href="{{url_for('social_chats')}}" class="{{'active' if tab=='chat' else ''}}">💬<span>แชท</span></a><a href="{{url_for('social_profile')}}" class="{{'active' if tab=='profile' else ''}}">👤<span>โปรไฟล์</span></a></div>'''

def probe_video_duration(path):
    exe=shutil.which("ffprobe")
    if not exe: return 0.0
    try:
        out=subprocess.check_output([exe,"-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)],stderr=subprocess.DEVNULL,timeout=8).decode().strip()
        return float(out) if out else 0.0
    except Exception:
        return 0.0

def social_feed_rows(conn, viewer_id):
    posts=conn.execute("""SELECT p.*,u.username,u.display_name,u.avatar_file,
        (SELECT COUNT(*) FROM social_likes l WHERE l.post_id=p.id) like_count,
        (SELECT COUNT(*) FROM social_comments c WHERE c.post_id=p.id) comment_count,
        EXISTS(SELECT 1 FROM social_likes l2 WHERE l2.post_id=p.id AND l2.user_id=?) liked,
        EXISTS(SELECT 1 FROM social_follows f WHERE f.follower_id=? AND f.following_id=p.user_id) following
        FROM social_posts p JOIN social_users u ON u.id=p.user_id
        WHERE p.active=1 ORDER BY p.id DESC""",(viewer_id,viewer_id)).fetchall()
    result=[]
    for p in posts:
        imgs=conn.execute("SELECT image_file FROM social_post_images WHERE post_id=? ORDER BY sort_order,id",(p["id"],)).fetchall()
        d=dict(p); d["images"]=[x["image_file"] for x in imgs]; result.append(d)
    return result

@app.route("/social/register",methods=["GET","POST"])
def social_register():
    if request.method=="POST":
        require_csrf(); username=request.form.get("username","").strip(); password=request.form.get("password",""); display=request.form.get("display_name","").strip() or username
        if len(username)<2 or len(username)>32 or len(password)<4: flash("ชื่อ 2-32 ตัวอักษร และรหัสอย่างน้อย 4 ตัว","error")
        elif not request.files.get("avatar"): flash("กรุณาเลือกรูปโปรไฟล์","error")
        else:
            try: avatar=save_upload(request.files.get("avatar"),"socialavatar")
            except ValueError as e: avatar=""; flash(str(e),"error")
            if avatar:
                conn=db(); exists=conn.execute("SELECT id FROM social_users WHERE username=?",(username,)).fetchone()
                if exists: conn.close(); flash("ชื่อผู้ใช้นี้มีแล้ว","error")
                else:
                    cur=conn.execute("INSERT INTO social_users(username,password_hash,display_name,avatar_file,created_at,updated_at) VALUES(?,?,?,?,?,?)",(username,generate_password_hash(password),display,avatar,now(),now())); uid=cur.lastrowid
                    chat_id=sync_social_to_chat(conn,uid,username,display,avatar,""); conn.commit(); conn.close(); session["social_user_id"]=uid; session["chat_user_id"]=chat_id; flash("สมัครบัญชีวิดีโอแล้ว","success"); return redirect(url_for("social_home"))
    body='''<section class="login"><div class="card"><h1>📺 สมัครระบบวิดีโอ</h1><p>ต้องสมัครก่อนจึงจะดูคลิปและโพสต์ได้</p><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อผู้ใช้</label><input name="username" maxlength="32" required><label>รหัส</label><input name="password" type="password" minlength="4" required><label>ชื่อโปรไฟล์</label><input name="display_name" maxlength="50" required><label>รูปภาพโปรไฟล์</label><input name="avatar" type="file" accept="image/*" required><button class="btn primary">ตกลง / เริ่มดูวิดีโอ</button></form><p><a class="btn" href="/social/login">มีบัญชีแล้ว? เข้าสู่ระบบ</a></p></div></section>'''
    return page("สมัครระบบวิดีโอ",body)

@app.route("/social/login",methods=["GET","POST"])
def social_login():
    if request.method=="POST":
        require_csrf(); conn=db(); row=conn.execute("SELECT * FROM social_users WHERE username=?",(request.form.get("username","").strip(),)).fetchone()
        if row and check_password_hash(row["password_hash"],request.form.get("password","")):
            chat_id=sync_social_to_chat(conn,row["id"],row["username"],row["display_name"],row["avatar_file"],row["bio"]); conn.commit(); conn.close(); session["social_user_id"]=row["id"]; session["chat_user_id"]=chat_id; return redirect(url_for("social_home"))
        conn.close(); flash("ชื่อผู้ใช้หรือรหัสไม่ถูกต้อง","error")
    body='''<section class="login"><div class="card"><h1>📺 เข้าสู่ระบบวิดีโอ</h1><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อผู้ใช้</label><input name="username" required><label>รหัส</label><input name="password" type="password" required><button class="btn primary">เข้าสู่ระบบ</button></form><p><a href="{{url_for('social_register')}}">สมัครบัญชีใหม่</a></p></div></section>'''
    return page("เข้าสู่ระบบวิดีโอ",body)

@app.get("/social/logout")
def social_logout():
    session.pop("social_user_id",None); return redirect(url_for("home"))

@app.get("/social")
def social_home():
    if not require_social_user(): return redirect(url_for("social_register"))
    uid=session["social_user_id"]; conn=db(); posts=social_feed_rows(conn,uid); user=conn.execute("SELECT * FROM social_users WHERE id=?",(uid,)).fetchone(); conn.close()
    body='''<section class="social-shell"><div class="social-top"><b>📺 สมไอซ์ Video</b><div><a class="btn" href="{{url_for('home')}}">🏯</a><a class="btn" href="{{url_for('social_create')}}">＋</a></div></div><div class="social-feed" id="socialFeed">
    {% for p in posts %}<article class="social-post" id="post-{{p.id}}"><div class="social-media">{% if p.video_file %}<video src="{{url_for('uploaded_file',filename=p.video_file)}}" playsinline muted loop preload="metadata"></video>{% elif p.images %}<div class="social-carousel">{% for im in p.images %}<img src="{{url_for('uploaded_file',filename=im)}}">{% endfor %}</div>{% endif %}</div><div class="social-gradient"></div><div class="social-info"><a class="social-user" href="{{url_for('social_user',user_id=p.user_id)}}">{% if p.avatar_file %}<img src="{{url_for('uploaded_file',filename=p.avatar_file)}}">{% else %}👤{% endif %}<b>{{p.display_name or p.username}}</b></a><p>{{p.caption}}</p></div><div class="social-actions"><a href="{{url_for('social_user',user_id=p.user_id)}}">👤</a><button onclick="likePost({{p.id}},this)">{{'❤️' if p.liked else '🤍'}}<small>{{p.like_count}}</small></button><button onclick="commentPost({{p.id}})">💬<small>{{p.comment_count}}</small></button>{% if p.user_id!=user.id %}<a href="{{url_for('social_chat',user_id=p.user_id)}}">✉️</a>{% endif %}</div></article>{% else %}<div class="empty">ยังไม่มีคลิปหรือโพสต์ กด ＋ เพื่อโพสต์แรก</div>{% endfor %}</div>{{social_nav|safe}}</section>
    <script>const csrf={{csrf_token()|tojson}};const obs=new IntersectionObserver(es=>es.forEach(e=>{const v=e.target.querySelector('video');if(v){if(e.isIntersecting)v.play().catch(()=>{});else v.pause()}}),{threshold:.7});document.querySelectorAll('.social-post').forEach(x=>obs.observe(x));async function likePost(id,b){let r=await fetch('/social/post/'+id+'/like',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:'_csrf='+encodeURIComponent(csrf)});if(r.ok){let d=await r.json();b.firstChild.textContent=d.liked?'❤️':'🤍';b.querySelector('small').textContent=d.count}}async function commentPost(id){let t=prompt('พิมพ์ความคิดเห็น');if(!t)return;let f=new URLSearchParams({_csrf:csrf,text:t});let r=await fetch('/social/post/'+id+'/comment',{method:'POST',body:f});if(r.ok)location.reload()}</script>'''
    return page("สมไอซ์ Video",body,posts=posts,user=user,social_nav=render_template_string(SOCIAL_NAV,tab="feed"))

@app.route("/social/create",methods=["GET","POST"])
def social_create():
    if not require_social_user(): return redirect(url_for("social_register"))
    uid=session["social_user_id"]
    if request.method=="POST":
        require_csrf(); caption=request.form.get("caption","").strip(); images=[x for x in request.files.getlist("images") if x and x.filename]
        if request.files.get("video") and request.files.get("video").filename: flash("ระบบโพสต์ใหม่รองรับเฉพาะรูปภาพ","error")
        elif not images: flash("กรุณาเลือกรูปภาพ","error")
        else:
            conn=db()
            try:
                cur=conn.execute("INSERT INTO social_posts(user_id,caption,created_at) VALUES(?,?,?)",(uid,caption,now())); pid=cur.lastrowid
                for i,f in enumerate(images):
                    name=save_upload(f,"socialimg"); conn.execute("INSERT INTO social_post_images(post_id,image_file,sort_order) VALUES(?,?,?)",(pid,name,i))
                conn.commit(); conn.close(); flash("โพสต์แล้ว","success"); return redirect(url_for("social_home"))
            except ValueError as e: conn.rollback(); conn.close(); flash(str(e),"error")
    body='''<section class="social-page"><div class="sectionhead"><h1>＋ ลงโพสต์</h1><a class="btn" href="{{url_for('social_home')}}">กลับวิดีโอ</a></div><div class="card"><form class="form" method="post" enctype="multipart/form-data" id="postForm"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ข้อความ/ชื่อคลิป</label><textarea name="caption" maxlength="1000" placeholder="เขียนรายละเอียด..." required></textarea><label>รูปภาพ (ไม่จำกัดจำนวน)</label><input id="images" name="images" type="file" accept="image/*" multiple><p class="muted">โพสต์ใหม่รองรับรูปภาพหลายรูป ไม่จำกัดจำนวนต่อโพสต์</p><button class="btn primary">เผยแพร่</button></form></div></section><script>const ims=document.getElementById('images');</script>'''
    return page("ลงโพสต์",body)

@app.post("/social/post/<int:post_id>/like")
def social_like(post_id):
    if not require_social_user(): return {"error":"login_required"},401
    uid=session["social_user_id"]; conn=db(); exists=conn.execute("SELECT 1 FROM social_likes WHERE post_id=? AND user_id=?",(post_id,uid)).fetchone()
    if exists: conn.execute("DELETE FROM social_likes WHERE post_id=? AND user_id=?",(post_id,uid)); liked=False
    else: conn.execute("INSERT OR IGNORE INTO social_likes(post_id,user_id,created_at) VALUES(?,?,?)",(post_id,uid,now())); liked=True
    count=conn.execute("SELECT COUNT(*) n FROM social_likes WHERE post_id=?",(post_id,)).fetchone()["n"]; conn.commit(); conn.close(); return {"liked":liked,"count":count}

@app.post("/social/post/<int:post_id>/comment")
def social_comment(post_id):
    if not require_social_user(): return {"error":"login_required"},401
    textv=request.form.get("text","").strip()
    if not textv: return {"error":"empty"},400
    conn=db(); exists=conn.execute("SELECT id FROM social_posts WHERE id=? AND active=1",(post_id,)).fetchone()
    if not exists: conn.close(); return {"error":"not_found"},404
    conn.execute("INSERT INTO social_comments(post_id,user_id,text,created_at) VALUES(?,?,?,?)",(post_id,session["social_user_id"],textv,now())); conn.commit(); conn.close(); return {"ok":True}

@app.get("/social/user/<int:user_id>")
def social_user(user_id):
    if not require_social_user(): return redirect(url_for("social_register"))
    uid=session["social_user_id"]; conn=db(); user=conn.execute("SELECT * FROM social_users WHERE id=?",(user_id,)).fetchone()
    if not user: conn.close(); abort(404)
    following=bool(conn.execute("SELECT 1 FROM social_follows WHERE follower_id=? AND following_id=?",(uid,user_id)).fetchone()) if uid!=user_id else False
    followers=conn.execute("SELECT COUNT(*) n FROM social_follows WHERE following_id=?",(user_id,)).fetchone()["n"]; following_count=conn.execute("SELECT COUNT(*) n FROM social_follows WHERE follower_id=?",(user_id,)).fetchone()["n"]
    posts=social_feed_rows(conn,uid); posts=[p for p in posts if p["user_id"]==user_id]; conn.close()
    body='''<section class="social-page"><div class="sectionhead"><a class="btn" href="{{url_for('social_home')}}">←</a><h1>{{user.display_name}}</h1><a class="btn" href="{{url_for('social_profile')}}">👤</a></div><div class="card social-profile-card">{% if user.avatar_file %}<img class="avatar-large" src="{{url_for('uploaded_file',filename=user.avatar_file)}}">{% endif %}<h2>{{user.display_name}}</h2><p>@{{user.username}}</p><p>{{user.bio or 'ยังไม่มีรายละเอียด'}}</p><p>ผู้ติดตาม {{followers}} • กำลังติดตาม {{following_count}}</p>{% if user.id!=current_id %}<div class="actions"><form method="post" action="{{url_for('social_follow',user_id=user.id)}}"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><button class="btn {{'good' if following else 'primary'}}">{{'กำลังติดตาม' if following else 'ติดตาม'}}</button></form><a class="btn" href="{{url_for('social_chat',user_id=user.id)}}">💬 แชท</a></div>{% endif %}</div><div class="social-profile-grid">{% for p in posts %}<a href="{{url_for('social_home')}}#post-{{p.id}}" class="social-thumb">{% if p.video_file %}<video src="{{url_for('uploaded_file',filename=p.video_file)}}" muted></video>{% elif p.images %}<img src="{{url_for('uploaded_file',filename=p.images[0])}}">{% endif %}</a>{% else %}<div class="empty">ยังไม่มีโพสต์</div>{% endfor %}</div></section>'''
    return page("โปรไฟล์ผู้ใช้",body,user=user,following=following,followers=followers,following_count=following_count,current_id=uid)

@app.post("/social/user/<int:user_id>/follow")
def social_follow(user_id):
    if not require_social_user(): return redirect(url_for("social_register"))
    uid=session["social_user_id"]; conn=db()
    if uid!=user_id and conn.execute("SELECT id FROM social_users WHERE id=?",(user_id,)).fetchone():
        exists=conn.execute("SELECT id FROM social_follows WHERE follower_id=? AND following_id=?",(uid,user_id)).fetchone()
        if exists: conn.execute("DELETE FROM social_follows WHERE id=?",(exists["id"],))
        else: conn.execute("INSERT OR IGNORE INTO social_follows(follower_id,following_id,created_at) VALUES(?,?,?)",(uid,user_id,now()))
        conn.commit()
    conn.close(); return redirect(url_for("social_user",user_id=user_id))

@app.route("/social/profile",methods=["GET","POST"])
def social_profile():
    if not require_social_user(): return redirect(url_for("social_register"))
    uid=session["social_user_id"]; conn=db()
    if request.method=="POST":
        require_csrf(); username=request.form.get("username","").strip(); display=request.form.get("display_name","").strip() or username; bio=request.form.get("bio","").strip(); password=request.form.get("password","")
        row=conn.execute("SELECT * FROM social_users WHERE id=?",(uid,)).fetchone(); avatar=row["avatar_file"]
        if request.files.get("avatar"): avatar=save_upload(request.files["avatar"],"socialavatar")
        conflict=conn.execute("SELECT id FROM social_users WHERE username=? AND id!=?",(username,uid)).fetchone()
        if conflict: flash("ชื่อผู้ใช้นี้มีคนใช้แล้ว","error")
        elif len(username)<2 or len(username)>32: flash("ชื่อผู้ใช้ต้องมี 2-32 ตัวอักษร","error")
        else:
            if password: conn.execute("UPDATE social_users SET username=?,display_name=?,bio=?,avatar_file=?,password_hash=?,updated_at=? WHERE id=?",(username,display,bio,avatar,generate_password_hash(password),now(),uid))
            else: conn.execute("UPDATE social_users SET username=?,display_name=?,bio=?,avatar_file=?,updated_at=? WHERE id=?",(username,display,bio,avatar,now(),uid))
            chat_id=sync_social_to_chat(conn,uid,username,display,avatar,bio); conn.commit(); session["chat_user_id"]=chat_id; flash("บันทึกโปรไฟล์แล้ว","success")
    row=conn.execute("SELECT * FROM social_users WHERE id=?",(uid,)).fetchone(); followers=conn.execute("SELECT COUNT(*) n FROM social_follows WHERE following_id=?",(uid,)).fetchone()["n"]; following=conn.execute("SELECT COUNT(*) n FROM social_follows WHERE follower_id=?",(uid,)).fetchone()["n"]; posts=social_feed_rows(conn,uid); posts=[p for p in posts if p["user_id"]==uid]; conn.close()
    body='''<section class="social-page"><div class="sectionhead"><h1>👤 โปรไฟล์</h1><a class="btn" href="{{url_for('social_home')}}">🏠 วิดีโอ</a></div><div class="card"><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}">{% if row.avatar_file %}<img class="avatar-large" src="{{url_for('uploaded_file',filename=row.avatar_file)}}">{% endif %}<label>ชื่อผู้ใช้</label><input name="username" value="{{row.username}}" required><label>ชื่อโปรไฟล์</label><input name="display_name" value="{{row.display_name}}" required><label>รายละเอียด</label><textarea name="bio">{{row.bio}}</textarea><label>เปลี่ยนรหัส</label><input name="password" type="password" placeholder="เว้นว่างถ้าไม่เปลี่ยน"><label>เปลี่ยนรูป</label><input name="avatar" type="file" accept="image/*"><button class="btn primary">บันทึก</button></form></div><div class="card"><b>ผู้ติดตาม {{followers}} • กำลังติดตาม {{following}}</b><div class="actions" style="margin-top:10px"><a class="btn" href="{{url_for('social_create')}}">＋ ลงคลิป/รูป</a><a class="btn" href="{{url_for('social_chats')}}">💬 แชท</a><a class="btn bad" href="{{url_for('social_logout')}}">ออกจากระบบ</a></div></div><div class="social-profile-grid">{% for p in posts %}<div class="social-thumb">{% if p.video_file %}<video src="{{url_for('uploaded_file',filename=p.video_file)}}" controls></video>{% elif p.images %}<img src="{{url_for('uploaded_file',filename=p.images[0])}}">{% endif %}</div>{% endfor %}</div>{{social_nav|safe}}</section>'''
    return page("โปรไฟล์วิดีโอ",body,row=row,followers=followers,following=following,posts=posts,tab="profile",social_nav=render_template_string(SOCIAL_NAV,tab="profile"))

@app.get("/social/chats")
def social_chats():
    if not require_social_user(): return redirect(url_for("social_register"))
    uid=session["social_user_id"]; conn=db(); following=conn.execute("SELECT u.* FROM social_follows f JOIN social_users u ON u.id=f.following_id WHERE f.follower_id=? ORDER BY u.display_name,u.username",(uid,)).fetchall(); followers=conn.execute("SELECT u.* FROM social_follows f JOIN social_users u ON u.id=f.follower_id WHERE f.following_id=? ORDER BY u.display_name,u.username",(uid,)).fetchall(); conn.close()
    people=[]; seen=set()
    for r in list(following)+list(followers):
        if r["id"]!=uid and r["id"] not in seen: people.append(r); seen.add(r["id"])
    body='''<section class="social-page"><div class="sectionhead"><h1>💬 แชท</h1><a class="btn" href="{{url_for('social_home')}}">🏠</a></div><div class="card"><p>เลือกคนที่คุณติดตามหรือคนที่ติดตามคุณเพื่อเริ่มแชท</p><div class="list">{% for p in people %}<article class="item"><b>{{p.display_name}}</b><small> @{{p.username}}</small><a class="btn primary" href="{{url_for('social_chat',user_id=p.id)}}">แชท</a></article>{% else %}<div class="empty">ยังไม่มีคนสำหรับแชท ลองติดตามคนอื่นก่อน</div>{% endfor %}</div></div>{{social_nav|safe}}</section>'''
    return page("แชทวิดีโอ",body,people=people,tab="chat",social_nav=render_template_string(SOCIAL_NAV,tab="chat"))

@app.get("/social/chat/<int:user_id>")
def social_chat(user_id):
    if not require_social_user(): return redirect(url_for("social_register"))
    uid=session["social_user_id"]; conn=db(); me=conn.execute("SELECT * FROM social_users WHERE id=?",(uid,)).fetchone(); other=conn.execute("SELECT * FROM social_users WHERE id=?",(user_id,)).fetchone()
    if not other or uid==user_id: conn.close(); abort(404)
    a=sync_social_to_chat(conn,uid,me["username"],me["display_name"],me["avatar_file"],me["bio"]); b=sync_social_to_chat(conn,user_id,other["username"],other["display_name"],other["avatar_file"],other["bio"]); conn.commit(); conn.close()
    session["chat_user_id"]=a; cid=create_chat("social_private","แชทกับ "+(other["display_name"] or other["username"]),"chatuser:"+str(a),"chatuser:"+str(b),"",me["display_name"])
    return redirect(url_for("chat_room",chat_id=cid))

@app.route("/social/moderation",methods=["GET","POST"])
def social_moderation():
    if session.get("role")=="admin": allowed=True
    elif session.get("role")=="vinaya":
        conn=db(); r=conn.execute("SELECT enabled,content_delete_enabled FROM vinaya_officers WHERE id=?",(session.get("vinaya_id"),)).fetchone(); conn.close(); allowed=bool(r and r["enabled"] and r["content_delete_enabled"])
    else: allowed=False
    if not allowed: return redirect(url_for("social_register"))
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); pid=int(request.form.get("id",0))
        if action=="delete_post": conn.execute("DELETE FROM social_posts WHERE id=?",(pid,)); conn.commit(); flash("ลบโพสต์แล้ว","success")
        return redirect(url_for("social_moderation"))
    posts=conn.execute("SELECT p.*,u.username,u.display_name FROM social_posts p JOIN social_users u ON u.id=p.user_id ORDER BY p.id DESC").fetchall(); images_by_post={}
    for p in posts: images_by_post[p["id"]]=[x["image_file"] for x in conn.execute("SELECT image_file FROM social_post_images WHERE post_id=? ORDER BY sort_order,id",(p["id"],)).fetchall()]
    conn.close()
    body='''<section class="section"><h1>🛡️ ตรวจสอบเนื้อหาวิดีโอ</h1><p>สิทธิ์นี้ขึ้นอยู่กับ Admin ที่อนุญาตเท่านั้น</p><div class="list">{% for p in posts %}<article class="item"><b>{{p.display_name}}</b> • {{p.created_at}}<p>{{p.caption}}</p>{% if p.video_file %}<video src="{{url_for('uploaded_file',filename=p.video_file)}}" controls style="max-width:300px"></video>{% endif %}{% set ims = [] %}{% if p.id %}{% endif %}<div>{% for im in images_by_post.get(p.id, []) %}<img class="preview" src="{{url_for('uploaded_file',filename=im)}}">{% endfor %}</div><form method="post" style="margin-top:8px" onsubmit="return confirm('ลบโพสต์นี้หรือไม่?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete_post"><input type="hidden" name="id" value="{{p.id}}"><button class="btn bad">ลบโพสต์</button></form></article>{% else %}<div class="empty">ไม่มีโพสต์</div>{% endfor %}</div></section>'''
    return page("ตรวจสอบวิดีโอ",body,posts=posts,images_by_post=images_by_post)

@app.route("/admin/social",methods=["GET","POST"])
@admin_required
def admin_social():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); uid=int(request.form.get("id",0)); pid=int(request.form.get("post_id",0))
        if action=="delete_user": conn.execute("DELETE FROM social_users WHERE id=?",(uid,)); conn.commit(); flash("ลบบัญชีผู้ใช้ระบบวิดีโอแล้ว","success")
        elif action=="delete_post": conn.execute("DELETE FROM social_posts WHERE id=?",(pid,)); conn.commit(); flash("ลบโพสต์แล้ว","success")
        return redirect(url_for("admin_social"))
    users=conn.execute("SELECT u.*,COUNT(p.id) post_count FROM social_users u LEFT JOIN social_posts p ON p.user_id=u.id GROUP BY u.id ORDER BY u.id DESC").fetchall(); posts=conn.execute("SELECT p.*,u.username,u.display_name FROM social_posts p JOIN social_users u ON u.id=p.user_id ORDER BY p.id DESC LIMIT 100").fetchall(); conn.close()
    body='''<section class="section"><div class="sectionhead"><h1>📺 จัดการระบบวิดีโอ</h1><a class="btn" href="{{url_for('admin')}}">← หลังบ้าน</a></div><div class="card"><h2>บัญชีผู้ใช้</h2><div class="list">{% for u in users %}<article class="item"><b>{{u.display_name}}</b> • @{{u.username}} • {{u.post_count}} โพสต์<form method="post" style="display:inline" onsubmit="return confirm('ลบบัญชีและโพสต์ทั้งหมดของผู้ใช้นี้หรือไม่?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete_user"><input type="hidden" name="id" value="{{u.id}}"><button class="btn bad">ลบบัญชี</button></form></article>{% else %}<div class="empty">ยังไม่มีผู้ใช้</div>{% endfor %}</div></div><div class="card"><h2>โพสต์ทั้งหมด</h2><div class="list">{% for p in posts %}<article class="item"><b>{{p.display_name}}</b> • {{p.created_at}}<p>{{p.caption}}</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete_post"><input type="hidden" name="post_id" value="{{p.id}}"><button class="btn bad">ลบโพสต์</button></form></article>{% endfor %}</div></div></section>'''
    return page("จัดการระบบวิดีโอ",body,users=users,posts=posts)


# Chat / Marketplace simulation
# ============================================================

def store_user_row():
    uid=session.get("store_user_id")
    if not uid: return None
    conn=db(); row=conn.execute("SELECT * FROM store_users WHERE id=?",(uid,)).fetchone(); conn.close(); return row

def require_store_user():
    return bool(store_user_row())

def store_ranked_products(conn, where="", params=()):
    return conn.execute("SELECT p.*,u.username seller,COALESCE(COUNT(r.id),0) review_count,COALESCE(AVG(r.rating),0) avg_rating FROM store_products p JOIN store_users u ON u.id=p.seller_id LEFT JOIN store_reviews r ON r.product_id=p.id WHERE p.active=1 "+where+" GROUP BY p.id ORDER BY review_count DESC,p.id DESC",params).fetchall()

@app.route("/store/register",methods=["GET","POST"])
def store_register():
    if request.method=="POST":
        require_csrf(); username=request.form.get("username","").strip(); password=request.form.get("password","")
        if len(username)<2 or len(username)>32 or len(password)<4: flash("ชื่อผู้ใช้ 2-32 ตัวอักษร และรหัสผู้ใช้อย่างน้อย 4 ตัว","error")
        else:
            conn=db(); exists=conn.execute("SELECT id FROM store_users WHERE username=?",(username,)).fetchone()
            if exists: flash("ชื่อผู้ใช้นี้มีแล้ว ให้เข้าสู่ระบบแทน","error")
            else:
                cur=conn.execute("INSERT INTO store_users(username,password_hash,display_name,created_at,updated_at) VALUES(?,?,?,?,?)",(username,generate_password_hash(password),username,now(),now())); uid=cur.lastrowid; conn.commit(); conn.close(); session["store_user_id"]=uid; flash("สมัครร้านค้าออนไลน์แล้ว","success"); return redirect(url_for("store_home"))
            conn.close()
    body="""<section class="login"><div class="card"><h1>🛍️ สมัครบัญชีร้านค้า</h1><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อผู้ใช้</label><input name="username" required><label>รหัสผู้ใช้</label><input type="password" name="password" required><button class="btn primary">สมัคร</button></form><p><a href="{{url_for('store_login')}}">มีบัญชีแล้ว → เข้าสู่ระบบ</a></p></div></section>"""
    return page("สมัครร้านค้า",body)

@app.route("/store/login",methods=["GET","POST"])
def store_login():
    if request.method=="POST":
        require_csrf(); conn=db(); row=conn.execute("SELECT * FROM store_users WHERE username=?",(request.form.get("username","").strip(),)).fetchone(); conn.close()
        if row and check_password_hash(row["password_hash"],request.form.get("password","")):
            session["store_user_id"]=row["id"]; flash("เข้าสู่ร้านค้าแล้ว","success"); return redirect(url_for("store_home"))
        flash("ชื่อผู้ใช้หรือรหัสไม่ถูกต้อง","error")
    body="""<section class="login"><div class="card"><h1>🛍️ เข้าสู่ร้านค้า</h1><form class="form" method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อผู้ใช้</label><input name="username" required><label>รหัสผู้ใช้</label><input type="password" name="password" required><button class="btn primary">เข้าสู่ระบบ</button></form><p><a href="{{url_for('store_register')}}">สมัครบัญชีใหม่</a></p></div></section>"""
    return page("เข้าสู่ร้านค้า",body)

@app.get("/store/logout")
def store_logout():
    session.pop("store_user_id",None); return redirect(url_for("store_home"))

@app.get("/store")
def store_home():
    conn=db(); products=store_ranked_products(conn)[:30]; conn.close()
    body="""<section class="section"><div class="sectionhead"><div><h1>🛍️ ร้านค้าออนไลน์</h1><p>สินค้าดิจิทัลในระบบจำลอง</p></div><a class="btn" href="{{url_for('home')}}">🏯 หน้าวัด</a></div><form class="card form" method="get" action="{{url_for('store_search')}}"><input name="q" placeholder="ค้นหาสินค้า..."><button class="btn primary">🔎 ค้นหา</button></form><div class="grid">{% for x in products %}<a class="card cardsmall" href="{{url_for('store_product',product_id=x.id)}}">{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<h3>{{x.name}}</h3><p>{{x.price}} บาท • ⭐ {{x.review_count}} รีวิว</p><small>ร้าน {{x.seller}}</small></a>{% else %}<div class="empty">ยังไม่มีสินค้า</div>{% endfor %}</div><div class="card" style="margin-top:18px"><div class="actions"><a class="btn" href="{{url_for('store_profile')}}">👤 Profile</a>{% if user %}<a class="btn" href="{{url_for('store_seller')}}">🏪 สมัครร้านค้า/จัดการสินค้า</a><a class="btn" href="{{url_for('store_history')}}">🧾 ประวัติการซื้อ</a><a class="btn" href="{{url_for('store_logout')}}">ออกจากระบบ</a>{% else %}<a class="btn primary" href="{{url_for('store_login')}}">เข้าสู่ระบบ</a>{% endif %}</div></div></section>"""
    return page("ร้านค้า",body,products=products,user=store_user_row())

@app.get("/store/search")
def store_search():
    q=request.args.get("q","").strip(); conn=db();
    if q:
        products=store_ranked_products(conn,"AND (p.name LIKE ? OR p.description LIKE ?)",(f"%{q}%",f"%{q}%"))
    else: products=store_ranked_products(conn)
    conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>🔎 ค้นหาสินค้า</h1><a class="btn" href="{{url_for('store_home')}}">🏯 หน้าวัด</a></div><form class="card form" method="get"><input name="q" value="{{q}}" placeholder="ค้นหา..."><button class="btn primary">ค้นหา</button></form><div class="grid">{% for x in products %}<a class="card cardsmall" href="{{url_for('store_product',product_id=x.id)}}">{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}<h3>{{x.name}}</h3><p>{{x.price}} บาท • ⭐ {{x.review_count}} รีวิว</p></a>{% else %}<div class="empty">ไม่พบสินค้า</div>{% endfor %}</div></section>"""
    return page("ค้นหาร้านค้า",body,products=products,q=q)

@app.route("/store/profile",methods=["GET","POST"])
def store_profile():
    if not require_store_user(): return redirect(url_for("store_login"))
    uid=session["store_user_id"]; conn=db();
    if request.method=="POST":
        require_csrf(); display=request.form.get("display_name","").strip() or "ผู้ใช้"; bio=request.form.get("bio","").strip(); avatar=save_upload(request.files.get("avatar"),"storeavatar") if request.files.get("avatar") else ""
        if avatar: conn.execute("UPDATE store_users SET display_name=?,bio=?,avatar_file=?,updated_at=? WHERE id=?",(display,bio,avatar,now(),uid))
        else: conn.execute("UPDATE store_users SET display_name=?,bio=?,updated_at=? WHERE id=?",(display,bio,now(),uid))
        conn.commit()
    row=conn.execute("SELECT * FROM store_users WHERE id=?",(uid,)).fetchone(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>👤 Profile ร้านค้า</h1><a class="btn" href="{{url_for('store_home')}}">🏯 หน้าวัด</a></div><div class="card"><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}">{% if row.avatar_file %}<img class="avatar-large" src="{{url_for('uploaded_file',filename=row.avatar_file)}}">{% else %}<div class="avatar-large avatar-empty">👤</div>{% endif %}<label>ชื่อผู้ใช้</label><input value="{{row.username}}" disabled><label>ชื่อที่แสดง</label><input name="display_name" value="{{row.display_name}}"><label>รายละเอียด</label><textarea name="bio">{{row.bio}}</textarea><label>รูปโปรไฟล์</label><input type="file" name="avatar" accept="image/*"><button class="btn primary">บันทึก</button></form></div></section>"""
    return page("Profile ร้านค้า",body,row=row)

@app.route("/store/seller",methods=["GET","POST"])
def store_seller():
    if not require_store_user(): return redirect(url_for("store_login"))
    uid=session["store_user_id"]; conn=db(); user=conn.execute("SELECT * FROM store_users WHERE id=?",(uid,)).fetchone()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action")
        if action=="apply": conn.execute("UPDATE store_users SET is_seller=1,updated_at=? WHERE id=?",(now(),uid)); conn.commit(); flash("สมัครร้านค้าแล้ว","success")
        elif action=="add" and user["is_seller"]:
            try: price=max(0,int(request.form.get("price",0)))
            except ValueError: price=0
            image=save_upload(request.files.get("image"),"product") if request.files.get("image") else ""
            name=request.form.get("name","").strip(); desc=request.form.get("description","").strip(); digital=request.form.get("digital_content","")
            if not name or not digital: flash("ต้องใส่ชื่อสินค้าและเนื้อหาดิจิทัล/รหัสที่จะส่งให้ผู้ซื้อ","error")
            else: conn.execute("INSERT INTO store_products(seller_id,name,description,image_file,price,digital_content,created_at) VALUES(?,?,?,?,?,?,?)",(uid,name,desc,image,price,digital,now())); conn.commit(); flash("เพิ่มสินค้าแล้ว","success")
        elif action=="delete":
            pid=int(request.form.get("id",0)); row=conn.execute("SELECT id FROM store_products WHERE id=? AND seller_id=?",(pid,uid)).fetchone()
            if row:
                conn.execute("DELETE FROM store_products WHERE id=?",(pid,)); conn.commit(); flash("ลบสินค้าแล้ว","success")
        user=conn.execute("SELECT * FROM store_users WHERE id=?",(uid,)).fetchone()
    products=conn.execute("SELECT p.*,COUNT(r.id) review_count FROM store_products p LEFT JOIN store_reviews r ON r.product_id=p.id WHERE p.seller_id=? GROUP BY p.id ORDER BY p.id DESC",(uid,)).fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>🏪 ร้านของฉัน</h1><a class="btn" href="{{url_for('store_home')}}">🏯 หน้าวัด</a></div>{% if not user.is_seller %}<div class="card"><h2>สมัครร้านค้า</h2><p>สมัครเพื่อเพิ่มสินค้าดิจิทัลของคุณ</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="apply"><button class="btn primary">สมัครร้านค้า</button></form></div>{% else %}<div class="card"><h2>เพิ่มสินค้า</h2><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="add"><label>ชื่อสินค้า</label><input name="name" required><label>รายละเอียด</label><textarea name="description" required></textarea><label>รูปสินค้า</label><input type="file" name="image" accept="image/*"><label>ราคา (บาท - ระบบจำลอง)</label><input type="number" name="price" min="0" value="0"><label>เนื้อหาดิจิทัล/รหัสที่จะส่งหลังซื้อ</label><textarea name="digital_content" required></textarea><button class="btn primary">ลงสินค้า</button></form></div>{% endif %}<div class="list">{% for x in products %}<article class="item"><b>{{x.name}}</b> • {{x.price}} บาท • ⭐ {{x.review_count}} รีวิว<form method="post" style="display:inline" onsubmit="return confirm('ลบสินค้านี้?')"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="delete"><input type="hidden" name="id" value="{{x.id}}"><button class="btn bad">ลบ</button></form></article>{% else %}<div class="empty">ยังไม่มีสินค้า</div>{% endfor %}</div></section>"""
    return page("ร้านของฉัน",body,user=user,products=products)

@app.route("/store/product/<int:product_id>",methods=["GET","POST"])
def store_product(product_id):
    conn=db(); product=conn.execute("SELECT p.*,u.username seller, u.display_name seller_name FROM store_products p JOIN store_users u ON u.id=p.seller_id WHERE p.id=? AND p.active=1",(product_id,)).fetchone()
    if not product: conn.close(); abort(404)
    if request.method=="POST":
        if not require_store_user(): conn.close(); return redirect(url_for("store_login"))
        require_csrf(); uid=session["store_user_id"]; action=request.form.get("action")
        if action=="buy":
            if uid==product["seller_id"]: flash("เจ้าของร้านไม่สามารถซื้อสินค้าตัวเองได้","error")
            else:
                conn.execute("INSERT INTO store_purchases(buyer_id,product_id,seller_id,price,digital_content,created_at) VALUES(?,?,?,?,?,?)",(uid,product_id,product["seller_id"],product["price"],product["digital_content"],now())); conn.commit(); flash("ซื้อสินค้าจำลองแล้ว ดูรหัสได้ที่ประวัติการซื้อ","success")
        elif action=="review":
            bought=conn.execute("SELECT id FROM store_purchases WHERE buyer_id=? AND product_id=? LIMIT 1",(uid,product_id)).fetchone()
            if not bought: flash("ต้องซื้อสินค้าก่อนจึงรีวิวได้","error")
            else:
                try: rating=max(1,min(5,int(request.form.get("rating",5))))
                except ValueError: rating=5
                img=save_upload(request.files.get("image"),"review") if request.files.get("image") else ""
                textv=request.form.get("review"," ").strip()
                conn.execute("INSERT INTO store_reviews(product_id,buyer_id,rating,text,image_file,created_at) VALUES(?,?,?,?,?,?) ON CONFLICT(product_id,buyer_id) DO UPDATE SET rating=excluded.rating,text=excluded.text,image_file=excluded.image_file,created_at=excluded.created_at",(product_id,uid,rating,textv,img,now())); conn.commit(); flash("บันทึกรีวิวแล้ว","success")
    reviews=conn.execute("SELECT r.*,u.username,u.display_name FROM store_reviews r JOIN store_users u ON u.id=r.buyer_id WHERE r.product_id=? ORDER BY r.id DESC",(product_id,)).fetchall(); bought=bool(session.get("store_user_id") and conn.execute("SELECT 1 FROM store_purchases WHERE buyer_id=? AND product_id=? LIMIT 1",(session["store_user_id"],product_id)).fetchone())
    conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>🛍️ {{product.name}}</h1><a class="btn" href="{{url_for('store_home')}}">🏯 หน้าวัด</a></div><div class="card">{% if product.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=product.image_file)}}">{% endif %}<h2>{{product.name}}</h2><p style="white-space:pre-wrap">{{product.description}}</p><h3>{{product.price}} บาท</h3><p>ร้าน: {{product.seller_name or product.seller}}</p>{% if user %}<form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="buy"><button class="btn primary">ซื้อสินค้า (จำลอง)</button></form>{% else %}<a class="btn primary" href="{{url_for('store_login')}}">เข้าสู่ระบบเพื่อซื้อ</a>{% endif %}</div>{% if bought %}<div class="card"><h2>⭐ รีวิวสินค้า</h2><form class="form" method="post" enctype="multipart/form-data"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="review"><label>คะแนน 1-5</label><select name="rating"><option>5</option><option>4</option><option>3</option><option>2</option><option>1</option></select><textarea name="review" placeholder="ข้อความรีวิว"></textarea><input type="file" name="image" accept="image/*"><button class="btn primary">ส่งรีวิว</button></form></div>{% endif %}<div class="list"><h2>รีวิวทั้งหมด ({{reviews|length}})</h2>{% for x in reviews %}<article class="item"><b>⭐ {{x.rating}} • {{x.display_name or x.username}}</b><p>{{x.text}}</p>{% if x.image_file %}<img class="preview" src="{{url_for('uploaded_file',filename=x.image_file)}}">{% endif %}</article>{% else %}<div class="empty">ยังไม่มีรีวิว</div>{% endfor %}</div></section>"""
    return page("สินค้า",body,product=product,reviews=reviews,bought=bought,user=store_user_row())

@app.get("/store/history")
def store_history():
    if not require_store_user(): return redirect(url_for("store_login"))
    uid=session["store_user_id"]; conn=db(); rows=conn.execute("SELECT p.*,sp.created_at bought_at,sp.digital_content,sp.price FROM store_purchases sp JOIN store_products p ON p.id=sp.product_id WHERE sp.buyer_id=? ORDER BY sp.id DESC",(uid,)).fetchall(); conn.close()
    body="""<section class="section"><div class="sectionhead"><h1>🧾 ประวัติการซื้อ</h1><a class="btn" href="{{url_for('store_home')}}">🏯 หน้าวัด</a></div><div class="list">{% for x in rows %}<article class="item"><h3>{{x.name}}</h3><p>{{x.price}} บาท • {{x.bought_at}}</p><div class="card"><b>ข้อมูลดิจิทัล/รหัส:</b><pre style="white-space:pre-wrap">{{x.digital_content}}</pre></div><a class="btn" href="{{url_for('store_product',product_id=x.id)}}">ดูสินค้า/รีวิว</a></article>{% else %}<div class="empty">ยังไม่มีประวัติการซื้อ</div>{% endfor %}</div></section>"""
    return page("ประวัติการซื้อ",body,rows=rows)

# ------------------------- Run -------------------------

@app.get("/health")
def health():
    return {"status":"ok","service":"somice-sangha"}

@app.errorhandler(413)
def too_large(_):
    return page("ไฟล์ใหญ่เกินไป","""<section class="section"><div class="card"><h1>ไฟล์ใหญ่เกินไป</h1><p>จำกัดไฟล์อัปโหลดไม่เกิน 64 MB</p><a class="btn" href="javascript:history.back()">กลับ</a></div></section>"""), 413

@app.route("/funeral/water", methods=["GET","POST"])
def funeral_water():
    act=funeral_activity("funeral_water")
    if not act or not act["is_open"]:
        flash("กิจกรรมรดน้ำศพยังไม่เปิด", "error")
        return redirect(url_for("home"))
    if request.method=="POST":
        require_csrf(); name=request.form.get("name","").strip()
        if not name: flash("กรุณากรอกชื่อหรือราชทินนาม", "error")
        else:
            conn=db(); conn.execute("INSERT INTO funeral_participants(activity_kind,name,created_at) VALUES(?,?,?)",("funeral_water",name,now())); conn.commit(); conn.close()
            flash("บันทึกการเข้าร่วมกิจกรรมแล้ว", "success"); return redirect(url_for("home"))
    body="""
    <section class="section funeral-page">
      <div class="funeral-scene water-scene"><div class="cloud c1"></div><div class="cloud c2"></div><div class="body-symbol"><div class="robe"></div><div class="head-symbol"></div></div><div class="hand-symbol"></div><div class="conch" id="conch">🐚</div><div class="water-drop" id="drop">💧</div></div>
      <div class="card funeral-panel"><h1>💧 รดน้ำศพ</h1><p class="muted">กดสังข์เพื่อร่วมกิจกรรม แล้วกรอกชื่อหรือราชทินนาม</p>
      <button class="funeral-action water-action" onclick="pourWater()">🐚 รดน้ำศพ</button>
      <form id="nameBox" class="form" method="post" style="display:none;margin-top:16px"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อหรือราชทินนาม</label><input name="name" required autofocus><button class="btn primary">ตกลง</button></form></div>
    </section>
    <style>
    .funeral-page{max-width:760px;margin:auto}.funeral-scene{height:360px;border-radius:24px;position:relative;overflow:hidden;background:linear-gradient(#8ed2ff,#fff0cf);box-shadow:0 12px 35px rgba(0,0,0,.12)}
    .cloud{position:absolute;width:120px;height:34px;background:#fff;border-radius:50px;opacity:.75}.cloud:before,.cloud:after{content:"";position:absolute;background:#fff;border-radius:50%}.cloud:before{width:45px;height:45px;left:20px;top:-18px}.cloud:after{width:60px;height:60px;right:20px;top:-28px}.c1{left:8%;top:55px}.c2{right:8%;top:95px;transform:scale(.75)}
    .body-symbol{position:absolute;left:12%;bottom:55px;width:62%;height:125px;background:#d6a06d;border-radius:70px 45px 30px 35px;transform:rotate(-2deg);box-shadow:0 8px 0 rgba(117,72,35,.12)}.robe{position:absolute;inset:28px 5px 0;background:#d8892b;border-radius:50px 35px 28px 25px}.head-symbol{position:absolute;right:-42px;top:8px;width:85px;height:85px;border-radius:50%;background:#d9a06e}.hand-symbol{position:absolute;left:48%;bottom:112px;width:115px;height:30px;background:#d9a06e;border-radius:30px;transform:rotate(8deg);z-index:3}.conch{position:absolute;left:44%;bottom:36px;font-size:62px;z-index:4;transition:.8s}.conch.pour{transform:translate(25px,-70px) rotate(-35deg)}.water-drop{position:absolute;left:51%;bottom:100px;font-size:25px;opacity:0;z-index:5}.water-drop.fall{animation:dropfall .8s ease-out forwards}@keyframes dropfall{0%{opacity:0;transform:translateY(-15px)}30%{opacity:1}100%{opacity:1;transform:translateY(45px)}}.funeral-panel{margin-top:18px;text-align:center}.funeral-action{border:0;border-radius:999px;padding:16px 30px;font-size:20px;font-weight:700;cursor:pointer}.water-action{background:#c9873b;color:#fff}
    </style><script>function pourWater(){document.getElementById('conch').classList.add('pour');document.getElementById('drop').classList.add('fall');setTimeout(()=>document.getElementById('nameBox').style.display='block',900)}</script>
    """
    return page("รดน้ำศพ",body)

@app.route("/funeral/cremation", methods=["GET","POST"])
def funeral_cremation():
    act=funeral_activity("funeral_cremation")
    if not act or not act["is_open"]:
        flash("กิจกรรมฌาปนกิจยังไม่เปิด", "error"); return redirect(url_for("home"))
    if request.method=="POST":
        require_csrf(); name=request.form.get("name","").strip()
        if not name: flash("กรุณากรอกชื่อ", "error")
        else:
            conn=db(); conn.execute("INSERT INTO funeral_participants(activity_kind,name,created_at) VALUES(?,?,?)",("funeral_cremation",name,now())); conn.commit(); conn.close(); flash("ส่งรายชื่อผู้เข้าร่วมกิจกรรมให้ Admin แล้ว", "success"); return redirect(url_for("home"))
    body="""
    <section class="section funeral-page"><div class="funeral-scene cremation-scene" id="cremationScene"><div class="temple-roof"></div><div class="crematorium"><div class="door"></div><div class="fire" id="fire">🔥</div><div class="smoke"></div></div></div>
    <div class="card funeral-panel"><h1>🔥 ฌาปนกิจ</h1><p class="muted">กดปุ่มไฟเพื่อเริ่มฉากกิจกรรม</p><button class="funeral-action cremation-action" onclick="startCremation()">🔥</button><form id="cremationName" class="form" method="post" style="display:none;margin-top:16px"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><label>ชื่อผู้เข้าร่วม</label><input name="name" required><button class="btn primary">ตกลง</button></form></div></section>
    <style>.cremation-scene{height:380px;border-radius:24px;position:relative;overflow:hidden;background:linear-gradient(#86c8ff,#ffdca0);box-shadow:0 12px 35px rgba(0,0,0,.15)}.temple-roof{position:absolute;left:15%;top:48px;width:70%;height:35px;background:#9d3f2f;clip-path:polygon(50% 0,100% 100%,0 100%)}.crematorium{position:absolute;left:22%;bottom:45px;width:56%;height:235px;background:#e8d6bc;border:8px solid #b68b5a;border-radius:18px 18px 5px 5px;box-shadow:inset 0 0 0 5px #f8ecd9}.door{position:absolute;left:18%;bottom:0;width:64%;height:165px;background:#54463c;border-radius:10px 10px 0 0;transform-origin:bottom;transition:1.2s}.fire{position:absolute;left:42%;bottom:50px;font-size:75px;opacity:.1;z-index:2}.burn .fire{opacity:1;animation:flame .45s infinite alternate}@keyframes flame{to{transform:scale(1.08) translateY(-5px)}}.burn .door{transform:perspective(300px) rotateX(-70deg)}.smoke{position:absolute;left:48%;top:5px;width:35px;height:35px;border-radius:50%;background:rgba(90,90,90,.25);opacity:0}.burn .smoke{animation:smoke 2s infinite}@keyframes smoke{0%{opacity:.2;transform:translateY(0) scale(.7)}100%{opacity:0;transform:translateY(-80px) scale(1.8)}}.funeral-panel{text-align:center;margin-top:18px}.funeral-action{border:0;border-radius:50%;width:78px;height:78px;font-size:35px;cursor:pointer}.cremation-action{background:#df6b21;color:#fff}</style><script>function startCremation(){document.getElementById('cremationScene').classList.add('burn');setTimeout(()=>document.getElementById('cremationName').style.display='block',1400)}</script>
    """
    return page("ฌาปนกิจ",body)

@app.route("/admin/funeral-activities", methods=["GET","POST"])
@admin_required
def admin_funeral_activities():
    conn=db()
    if request.method=="POST":
        require_csrf(); action=request.form.get("action"); kind=request.form.get("kind")
        if action=="toggle":
            if kind in ("funeral_water","funeral_cremation") and not approved_death_exists():
                conn.close(); flash("ยังไม่มีพระมรณภาพที่ Admin อนุมัติ จึงยังเริ่มกิจกรรมไม่ได้", "error"); return redirect(url_for("admin_funeral_activities"))
            if kind=="funeral_cremation":
                water=conn.execute("SELECT is_open FROM activities WHERE kind='funeral_water'").fetchone()
                if water and water["is_open"]:
                    conn.close(); flash("ต้องปิดกิจกรรมรดน้ำศพก่อน จึงจะเริ่มกิจกรรมฌาปนกิจได้", "error"); return redirect(url_for("admin_funeral_activities"))
            val=1 if request.form.get("is_open")=="1" else 0; conn.execute("UPDATE activities SET is_open=? WHERE kind=?",(val,kind)); conn.commit(); flash("เปลี่ยนสถานะกิจกรรมแล้ว", "success")
        elif action=="participant":
            pid=int(request.form.get("id",0)); decision=request.form.get("decision"); emp_id=request.form.get("employee_id"); row=conn.execute("SELECT * FROM funeral_participants WHERE id=? AND status='pending'",(pid,)).fetchone()
            if row and decision=="approve" and emp_id:
                emp=conn.execute("SELECT * FROM employees WHERE id=?",(emp_id,)).fetchone()
                if emp:
                    conn.execute("UPDATE funeral_participants SET status='approved',employee_id=?,decided_at=? WHERE id=?",(emp_id,now(),pid)); conn.execute("UPDATE employees SET total_works=total_works+1 WHERE id=?",(emp_id,)); conn.execute("INSERT INTO works(employee_id,name,work_count,image_file,status,created_at) VALUES(?,?,?,?,?,?)",(emp_id,"กิจกรรม"+("รดน้ำศพ" if row["activity_kind"]=="funeral_water" else "ฌาปนกิจ"),1,"","approved",now())); conn.commit(); flash("อนุมัติและเพิ่ม 1 ผลงานให้พนักงานแล้ว", "success")
                else: flash("ไม่พบพนักงาน", "error")
            elif row and decision=="approve": flash("กรุณาเลือกพนักงานก่อนอนุมัติ", "error")
            elif row and decision=="reject": conn.execute("UPDATE funeral_participants SET status='rejected',decided_at=? WHERE id=?",(now(),pid)); conn.commit(); flash("ปฏิเสธรายชื่อแล้ว", "success")
        return redirect(url_for("admin_funeral_activities"))
    acts={r["kind"]:r for r in conn.execute("SELECT * FROM activities WHERE kind IN ('funeral_water','funeral_cremation')").fetchall()}; participants=conn.execute("SELECT * FROM funeral_participants ORDER BY id DESC").fetchall(); employees=conn.execute("SELECT * FROM employees ORDER BY display_name,username").fetchall(); conn.close()
    body="""
    <section class="section"><h1>🕯️ กิจกรรมรดน้ำศพ / ฌาปนกิจ</h1><p class="muted">สองกิจกรรมนี้แสดงหน้าแรกเฉพาะเมื่อ Admin กดเริ่ม และไม่มีห้องแชท</p><div class="grid">
    <div class="card"><h2>💧 กิจกรรมรดน้ำศพ</h2><p>สถานะ: <b>{{'เริ่มอยู่' if water.is_open else 'ไม่เริ่ม'}}</b></p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="kind" value="funeral_water"><input type="hidden" name="is_open" value="{{0 if water.is_open else 1}}"><button class="btn primary">{{'ปิดกิจกรรม' if water.is_open else 'เริ่มกิจกรรม'}}</button></form></div>
    <div class="card"><h2>🔥 กิจกรรมฌาปนกิจ</h2><p>สถานะ: <b>{{'เริ่มอยู่' if cremation.is_open else 'ไม่เริ่ม'}}</b></p><p class="muted">เริ่มได้เมื่อมีพระมรณภาพที่อนุมัติแล้ว และรดน้ำศพปิดแล้ว</p><form method="post"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="toggle"><input type="hidden" name="kind" value="funeral_cremation"><input type="hidden" name="is_open" value="{{0 if cremation.is_open else 1}}"><button class="btn bad">{{'ปิดกิจกรรม' if cremation.is_open else 'เริ่มกิจกรรม'}}</button></form></div></div>
    <h2 style="margin-top:22px">👥 รายชื่อผู้เข้าร่วม</h2><div class="list">{% for x in participants %}<article class="item"><h3>{{'💧' if x.activity_kind=='funeral_water' else '🔥'}} {{x.name}}</h3><p>{{'รดน้ำศพ' if x.activity_kind=='funeral_water' else 'ฌาปนกิจ'}} • {{x.status}} • {{x.created_at}}</p>{% if x.status=='pending' %}<form method="post" class="form"><input type="hidden" name="_csrf" value="{{csrf_token()}}"><input type="hidden" name="action" value="participant"><input type="hidden" name="id" value="{{x.id}}"><select name="employee_id"><option value="">-- เลือกพนักงาน --</option>{% for e in employees %}<option value="{{e.id}}">{{e.display_name or e.username}}{% if e.position %} • {{e.position}}{% endif %}</option>{% endfor %}</select><div class="actions"><button class="btn good" name="decision" value="approve">ตกลง + เพิ่ม 1 ผลงาน</button><button class="btn bad" name="decision" value="reject">ปฏิเสธ</button></div></form>{% endif %}</article>{% else %}<div class="empty">ยังไม่มีรายชื่อผู้เข้าร่วม</div>{% endfor %}</div></section>"""
    return page("กิจกรรมรดน้ำศพ / ฌาปนกิจ",body,water=acts.get("funeral_water",{"is_open":0}),cremation=acts.get("funeral_cremation",{"is_open":0}),participants=participants,employees=employees)



# ===================== ส่วนที่เพิ่มใหม่: ธนาคาร / แต่งตั้งมหาเถรสมาคม / แชตและประชุม =====================
from flask import jsonify, send_from_directory, g
from markupsafe import escape
from werkzeug.security import generate_password_hash as _hash, check_password_hash as _check

X_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "x_uploads")
os.makedirs(X_DIR, exist_ok=True)

def x_migrate():
    c = db()
    try:
        if "username" not in [r[1] for r in c.execute("PRAGMA table_info(x_members)")]:
            c.execute("ALTER TABLE x_members ADD COLUMN username TEXT DEFAULT ''"); c.commit()
    finally:
        c.close()

def x_q(sql, args=()):
    c = db()
    try:
        rows = c.execute(sql, args).fetchall(); c.commit(); return rows
    finally:
        c.close()

for _s in (
 "CREATE TABLE IF NOT EXISTS x_members(name TEXT PRIMARY KEY, pw TEXT, chief INTEGER)",
 "CREATE TABLE IF NOT EXISTS x_msgs(id INTEGER PRIMARY KEY, room TEXT, sender TEXT, body TEXT, file TEXT, at TEXT)",
 "CREATE TABLE IF NOT EXISTS x_meet(id INTEGER PRIMARY KEY, open INTEGER, talk INTEGER, agenda TEXT)",
 "INSERT OR IGNORE INTO x_meet VALUES(1,0,0,'')",
 "CREATE TABLE IF NOT EXISTS x_bank(no TEXT PRIMARY KEY, name TEXT UNIQUE, pw TEXT, bal INTEGER DEFAULT 0 CHECK(bal>=0))",
 "CREATE TABLE IF NOT EXISTS x_tx(id INTEGER PRIMARY KEY, src TEXT, dst TEXT, amt INTEGER, at TEXT)",
 "CREATE TABLE IF NOT EXISTS x_env(code TEXT PRIMARY KEY, owner TEXT, each INTEGER, remain INTEGER)",
 "CREATE TABLE IF NOT EXISTS x_claim(code TEXT, no TEXT, PRIMARY KEY(code,no))"):
    x_q(_s)
x_migrate()

# การดึงข้อมูลเรียลไทม์ต้องไม่ถูกนับเป็นการยิงเว็บ
_old_burst = detect_request_burst
def detect_request_burst():
    return False if request.method == "GET" and request.path.startswith(("/x/api/", "/chat/api/")) else _old_burst()

X_PAGE = """<!doctype html><html lang=th><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>{{t}}</title><style>body{margin:0;font-family:'Sarabun',sans-serif;background:#f7f3fb;color:#24182f}
body{background:var(--bg,#f7f3fb)}main{max-width:640px;margin:auto;padding:16px}h1{color:var(--accent,#6b2d5c)}section{background:var(--paper,#fff);border-radius:14px;padding:14px;margin:12px 0;border-top:4px solid #d4a017}
input,select,textarea,button{font:inherit;width:100%;box-sizing:border-box;padding:10px;margin:4px 0;border:1px solid #cbb8d6;border-radius:8px}
button{background:var(--accent,#6b2d5c);color:#fff}img,video,audio{max-width:100%}#log p{background:#8881;padding:10px 12px;border-radius:14px}label{display:block}a{color:#6b2d5c}</style>
<main><a href="/">← หน้าแรก</a>{% if x_ids() %} · <a href="/x/changepw">🔑 เปลี่ยนรหัส</a>{% endif %}<h1>{{t}}</h1>{% for m in get_flashed_messages() %}<section>{{m}}</section>{% endfor %}"""

def x_page(t, body, **kw):
    return render_template_string(X_PAGE + body + "</main></html>", t=t, **kw)

T = '<input type=hidden name=_csrf value="{{csrf_token()}}">'

def x_who():
    if session.get("role") == "admin":
        return "พระมหากษัตริย์", True
    r = x_q("SELECT * FROM x_members WHERE name=?", (session.get("xm", ""),))
    if not r: return None, False
    return ("สมเด็จพระสังฆราช" if r[0]["chief"] else r[0]["name"]), bool(r[0]["chief"])

@app.route("/x/council", methods=["GET", "POST"])
def x_council():
    f = request.form
    if request.method == "POST":
        require_csrf()
        who, chief = x_who()
        if f.get("do") == "login":
            r = x_q("SELECT * FROM x_members WHERE (username<>'' AND username=?) OR name=?", (f.get("name", "").strip(), f.get("name", "").strip()))
            if r and _check(r[0]["pw"], f.get("pw", "")): session["xm"] = r[0]["name"]
            else: flash("ชื่อหรือรหัสไม่ถูกต้อง")
        elif not chief: abort(403)
        elif f.get("do") == "appoint":
            name, why, pw = f.get("name"), f.get("why", "").strip(), f.get("pw", "")
            m = x_q("SELECT * FROM temples WHERE name=?", (name,))
            top = 1 if f.get("chief") and session.get("role") == "admin" else 0
            if not m or not why or len(pw) < 4 or pw != f.get("pw2"): flash("เลือกพระ ใส่เหตุผล และรหัสอย่างน้อย 4 ตัว")
            elif x_q("SELECT 1 FROM x_members WHERE name=?", (name,)): flash("รูปนี้ได้รับแต่งตั้งแล้ว")
            else:
                x_q("INSERT INTO x_members(name,pw,chief) VALUES(?,?,?)", (name, _hash(pw), top))
                x_q("INSERT INTO council(royal_name,active_date,temple,details,position,created_at) VALUES(?,?,?,?,?,?)",
                    (name, now()[:10], m[0]["temple"], f"แต่งตั้งเมื่อ {now()} โดย {who}\nเหตุผล: {why}",
                     "สมเด็จพระสังฆราช" if top else "กรรมการมหาเถรสมาคม", now()))
                flash("แต่งตั้งเรียบร้อย ดูได้ในทะเบียนมหาเถรสมาคม")
        elif f.get("do") == "meet":
            if f.get("meetact") == "stop":
                for r in x_q("SELECT file FROM x_msgs WHERE room='meet' AND file<>''"):
                    try: os.remove(os.path.join(X_DIR, r["file"]))
                    except OSError: pass
                x_q("DELETE FROM x_msgs WHERE room='meet'"); x_q("UPDATE x_meet SET open=0,talk=0,agenda=''")
            else: x_q("UPDATE x_meet SET open=1,talk=?,agenda=?", (int("talk" in f), f.get("agenda", "")))
        return redirect(url_for("x_council"))
    who, chief = x_who()
    return x_page("มหาเถรสมาคม", """
{% if not who %}<section><form method=post>""" + T + """<input type=hidden name=do value=login><h2>เข้าสู่ระบบมหาเถรสมาคม / สมเด็จพระสังฆราช</h2><input name=name placeholder="ชื่อผู้ใช้ (หรือชื่อราชทินนาม)" autocomplete=username required><input name=pw type=password placeholder="รหัส" autocomplete=current-password required><button>เข้าสู่ระบบ</button></form></section>
{% else %}{% if chief %}<section style="border-top-color:#9a7417"><b>👑 ระบบจัดการกลางของสมเด็จพระสังฆราช</b><br>แต่งตั้งกรรมการ ควบคุมการประชุม และออกใบประกาศนียบัตร อยู่ด้านล่าง</section>{% endif %}<section><a href="/x/room/chat">💬 แชตพูดคุย</a><br><br><a href="/x/room/meet">🏛️ ห้องประชุม {{'(เปิดอยู่)' if m.open else '(ปิด)'}}</a>{% if chief %}<br><br><a href="/x/cert">🎓 ใบประกาศนียบัตรนักธรรมและเปรียญธรรม</a>{% endif %}</section>{% endif %}
{% if chief %}<section><h2>เพิ่มกรรมการ</h2><form method=post>""" + T + """<input type=hidden name=do value=appoint><select name=name>{% for p in monks %}<option>{{p.name}}</option>{% endfor %}</select><textarea name=why placeholder="เหตุผลที่แต่งตั้ง" required></textarea><input name=pw type=password autocomplete=new-password placeholder="ตั้งรหัส (อย่างน้อย 4 ตัว)" required><input name=pw2 type=password autocomplete=new-password placeholder="พิมพ์รหัสอีกครั้ง" required>{% if session.role=='admin' %}<label><input type=checkbox name=chief style="width:auto"> เป็นสมเด็จพระสังฆราช</label>{% endif %}<button>แต่งตั้ง</button></form></section>
<section><h2>ควบคุมการประชุม</h2><form method=post>""" + T + """<input type=hidden name=do value=meet><input name=agenda value="{{m.agenda}}" placeholder="วาระ/เรื่องที่ประชุม"><label><input type=checkbox name=talk style="width:auto" {{'checked' if m.talk}}> ให้กรรมการส่งข้อความได้</label><button name=meetact value=start>{{'บันทึกวาระ' if m.open else 'เริ่มประชุม'}}</button>{% if m.open %}<button name=meetact value=stop style="background:#9a3c32" formnovalidate>หยุดประชุม (ลบข้อความทั้งหมด)</button>{% endif %}</form></section>{% endif %}""",
        who=who, chief=chief, m=x_q("SELECT * FROM x_meet")[0], monks=x_q("SELECT DISTINCT name FROM temples ORDER BY name"))

def x_room_ok(room):
    who, chief = x_who()
    return bool(who) and room in ("chat", "meet") and (room == "chat" or chief or bool(x_q("SELECT open FROM x_meet")[0]["open"]))

@app.get("/x/room/<room>")
def x_room(room):
    if not x_room_ok(room):
        return x_page("ยังเข้าไม่ได้", "<section>⛔ ยังไม่ได้เปิดประชุม หรือยังไม่ได้เข้าสู่ระบบกรรมการ<br><a href='/x/council'>กลับ</a></section>"), 403
    return x_page("ห้องประชุม" if room == "meet" else "แชตมหาเถรสมาคม", """<style>#log{height:55vh;overflow-y:auto}#log p{width:fit-content;max-width:82%;white-space:pre-wrap;border-radius:18px 18px 18px 4px}#log p.me{margin-left:auto;background:var(--accent,#6b2d5c);color:#fff;border-radius:18px 18px 4px 18px}#log small{display:block;opacity:.75}#ag{font-weight:bold}</style>
<section id=ag></section><section id=log></section><section><form id=f>""" + T + """<textarea name=body placeholder="พิมพ์ข้อความ"></textarea><input type=file name=file accept="image/*,video/*,audio/*"><button>ส่ง ➤</button></form><button id=rec>🎙️ อัดเสียง</button></section>
<script>const R={{room|tojson}},ME={{me|tojson}},$=i=>document.getElementById(i);let last=0,st='',mr;
function add(m){if(m.id<=last)return;last=m.id;const p=document.createElement('p'),h=document.createElement('small');if(m.sender===ME)p.className='me';h.textContent=m.sender+' · '+m.at.slice(11,16);p.append(h,m.body);if(m.file){const e=m.file.split('.').pop(),k=/^(png|jpe?g|gif|webp)$/.test(e)?'img':/^(mp3|ogg|m4a|wav|weba)$/.test(e)?'audio':'video',el=document.createElement(k);el.src='/x/file/'+m.file;el.controls=true;p.append(document.createElement('br'),el)}$('log').append(p);$('log').scrollTop=1e9}
async function loop(){let wait=0;try{const r=await fetch(`/x/api/${R}?after=${last}&st=${encodeURIComponent(st)}`);if(r.status==403){alert('ปิดการประชุมแล้ว');location='/x/council';return}const d=await r.json();st=d.st;$('ag').textContent=R=='meet'?(d.open?'📌 วาระ: '+d.agenda:'ยังไม่เปิดประชุม'):'💬 คุยงาน';d.msgs.forEach(add)}catch(e){wait=1000}setTimeout(loop,wait)}
async function send(fd){const r=await fetch(`/x/api/${R}`,{method:'POST',body:fd});if(!r.ok||r.redirected)alert('ส่งไม่ได้ในขณะนี้');else $('f').reset()}
$('f').onsubmit=e=>{e.preventDefault();send(new FormData($('f')))};
$('rec').onclick=async()=>{if(mr&&mr.state=='recording')return mr.stop();const s=await navigator.mediaDevices.getUserMedia({audio:true}),c=[];mr=new MediaRecorder(s);mr.ondataavailable=e=>c.push(e.data);mr.onstop=()=>{s.getTracks().forEach(t=>t.stop());$('rec').textContent='🎙️ อัดเสียง';const fd=new FormData($('f'));fd.set('file',new Blob(c),mr.mimeType.includes('mp4')?'v.m4a':'v.weba');send(fd)};mr.start();$('rec').textContent='⏹️ หยุดและส่ง'};
loop()</script>""", room=room, me=x_who()[0])

@app.route("/x/api/<room>", methods=["GET", "POST"])
def x_api(room):
    if not x_room_ok(room): abort(403)
    who, chief = x_who()
    if request.method == "POST":
        require_csrf()
        m = x_q("SELECT * FROM x_meet")[0]
        if room == "meet" and not chief and not m["talk"]: abort(403)
        body, up, fn = request.form.get("body", "").strip()[:2000], request.files.get("file"), ""
        if up and up.filename:
            ext = up.filename.rsplit(".", 1)[-1].lower()
            if ext not in "png jpg jpeg gif webp mp4 webm mov mp3 ogg m4a wav weba".split(): abort(400)
            fn = secrets.token_hex(12) + "." + ext; up.save(os.path.join(X_DIR, fn))
        if body or fn: x_q("INSERT INTO x_msgs(room,sender,body,file,at) VALUES(?,?,?,?,?)", (room, who, body, fn, now()))
        return jsonify(ok=True)
    after, old = request.args.get("after", 0, type=int), request.args.get("st", "")
    end = time.time() + 20
    while True:  # รอจนมีข้อความหรือสถานะใหม่ แล้วตอบทันที
        if not x_room_ok(room): abort(403)
        m = x_q("SELECT * FROM x_meet")[0]; st = f"{m['open']}|{m['talk']}|{m['agenda']}"
        rows = x_q("SELECT * FROM x_msgs WHERE room=? AND id>? ORDER BY id", (room, after))
        if rows or st != old or time.time() > end:
            return jsonify(msgs=[dict(r) for r in rows], open=m["open"], agenda=m["agenda"], st=st)
        time.sleep(0.2)

@app.get("/x/file/<name>")
def x_file(name):
    if not x_who()[0]: abort(403)
    return send_from_directory(X_DIR, name)

def x_move(c, src, dst, amt):
    if src and c.execute("UPDATE x_bank SET bal=bal-? WHERE no=? AND bal>=?", (amt, src, amt)).rowcount != 1: raise ValueError("ยอดเงินไม่พอ")
    if dst and c.execute("UPDATE x_bank SET bal=bal+? WHERE no=?", (amt, dst)).rowcount != 1: raise ValueError("ไม่พบบัญชีปลายทาง")
    c.execute("INSERT INTO x_tx(src,dst,amt,at) VALUES(?,?,?,?)", (src, dst, amt, now()))

@app.route("/x/bank", methods=["GET", "POST"])
def x_bankpage():
    f = request.form
    if request.method == "POST":
        require_csrf(); do = f.get("do"); me = session.get("acct")
        c = db()
        try:
            c.execute("BEGIN IMMEDIATE")
            if do == "open":
                name, pw = f.get("name", "").strip(), f.get("pw", "")
                if not name or len(pw) < 4: raise ValueError("ใส่ชื่อและรหัสอย่างน้อย 4 ตัว")
                if c.execute("SELECT 1 FROM x_bank WHERE lower(name)=lower(?)", (name,)).fetchone(): raise ValueError("ชื่อนี้มีบัญชีแล้ว")
                no = str(secrets.randbelow(9 * 10**9) + 10**9)
                while c.execute("SELECT 1 FROM x_bank WHERE no=?", (no,)).fetchone(): no = str(secrets.randbelow(9 * 10**9) + 10**9)
                c.execute("INSERT INTO x_bank(no,name,pw) VALUES(?,?,?)", (no, name, _hash(pw))); session["acct"] = no
            elif do == "login":
                r = c.execute("SELECT * FROM x_bank WHERE name=?", (f.get("name"),)).fetchone()
                if not r or not _check(r["pw"], f.get("pw", "")): raise ValueError("ชื่อหรือรหัสไม่ถูกต้อง")
                session["acct"] = r["no"]
            elif do == "claim":
                e = c.execute("SELECT * FROM x_env WHERE code=?", (f.get("code", "").strip(),)).fetchone()
                if not me or not e or e["remain"] < 1: raise ValueError("ซองไม่ถูกต้องหรือหมดแล้ว")
                if c.execute("SELECT 1 FROM x_claim WHERE code=? AND no=?", (e["code"], me)).fetchone(): raise ValueError("คุณรับซองนี้แล้ว")
                c.execute("INSERT INTO x_claim VALUES(?,?)", (e["code"], me)); c.execute("UPDATE x_env SET remain=remain-1 WHERE code=?", (e["code"],))
                x_move(c, None, me, e["each"]); flash(f"ได้รับ {e['each']} บาท")
            else:
                amt, n = int(f.get("amt", 0)), int(f.get("n", 1))
                if not 0 < amt <= 10**9 or not 0 < n <= 1000: raise ValueError("จำนวนไม่ถูกต้อง")
                if do == "topup" and session.get("role") == "admin": x_move(c, None, f.get("to"), amt)
                elif do == "send" and me and f.get("to") != me: x_move(c, me, f.get("to"), amt)
                elif do == "env" and me:
                    x_move(c, me, None, amt * n); code = secrets.token_hex(4)
                    c.execute("INSERT INTO x_env VALUES(?,?,?,?)", (code, me, amt, n)); flash(f"รหัสซองของขวัญ: {code} (คนละ {amt} บาท {n} คน)")
                else: raise ValueError("ทำรายการไม่ได้")
                flash("ทำรายการสำเร็จ")
            c.commit()
        except ValueError as e:
            c.rollback(); flash(str(e))
        finally:
            c.close()
        return redirect(url_for("x_bankpage"))
    a = x_q("SELECT * FROM x_bank WHERE no=?", (session.get("acct", ""),))
    return x_page("🏦 ธนาคาร", """
{% if a %}<section>{{a.name}}<br>เลขบัญชี <b>{{a.no}}</b><h2 id=bal>{{'{:,.2f}'.format(a.bal)}} บาท</h2></section>
<section><form method=post>""" + T + """<input type=hidden name=do value=send><input name=to placeholder="เลขบัญชีผู้รับ" required><input name=amt type=number min=1 placeholder="จำนวนเงิน" required><button>โอนเงิน</button></form></section>
<section><form method=post>""" + T + """<input type=hidden name=do value=env><input name=amt type=number min=1 placeholder="เงินต่อคน" required><input name=n type=number min=1 placeholder="จำนวนคน" required><button>สร้างซองของขวัญ</button></form>
<form method=post>""" + T + """<input type=hidden name=do value=claim><input name=code placeholder="รหัสซอง" required><button>เปิดซอง</button></form></section>
<script>setInterval(async()=>{const r=await fetch('/x/api/bank');if(r.ok)bal.textContent=(await r.json()).bal.toLocaleString('th-TH',{minimumFractionDigits:2,maximumFractionDigits:2})+' บาท'},5000)</script>
{% else %}{% for d,l in [('login','เข้าสู่ระบบ'),('open','เปิดบัญชีใหม่')] %}<section><form method=post>""" + T + """<input type=hidden name=do value={{d}}><input name=name placeholder="ชื่อบัญชี" required><input type=password name=pw placeholder="รหัส" required><button>{{l}}</button></form></section>{% endfor %}{% endif %}
{% if session.role=='admin' %}<section><h2>แจกเงิน (admin)</h2><form method=post>""" + T + """<input type=hidden name=do value=topup><select name=to>{% for u in users %}<option value="{{u.no}}">{{u.name}} - {{u.no}}</option>{% endfor %}</select><input name=amt type=number min=1 required><button>แจกเงิน</button></form></section>{% endif %}""",
        a=a[0] if a else None, users=x_q("SELECT no,name FROM x_bank"))

@app.get("/x/api/bank")
def x_balance():
    r = x_q("SELECT bal FROM x_bank WHERE no=?", (session.get("acct", ""),))
    return jsonify(bal=r[0]["bal"] if r else 0)

def x_setpw(name, pw):
    x_q("INSERT OR IGNORE INTO x_members(name,pw,chief,username) VALUES(?,?,0,'')", (name, ""))
    x_q("UPDATE x_members SET pw=? WHERE name=?", (_hash(pw), name))

x_q("CREATE TABLE IF NOT EXISTS x_web(id INTEGER PRIMARY KEY, name TEXT, theme INTEGER, logo TEXT)")
x_q("INSERT OR IGNORE INTO x_web VALUES(1,'พระสงฆ์สมไอซ์',0,'')")
X_THEMES = [("น้ำตาลเดิม","#f4efe7","#fffdf9","#171512","#7a4b24")]
for _n,_c in zip("แดง ส้มจีวร ทอง เขียว เขียวหยก ฟ้า น้ำเงิน ม่วง ชมพู เทา มรกต กรมท่า".split(),
    "#a3212b #b85408 #8a6500 #2e6b43 #0f7468 #1668a8 #243c8f #6b2d7c #a8326a #4d545c #08705a #1f2f55".split()):
    X_THEMES.append((_n+"สว่าง","#f6f4f1","#ffffff","#1c1a18",_c))
for _n,_b,_c in (("ดำแดง","#120c0c","#c0313c"),("ดำเทา","#111214","#6b737d"),("ดำทอง","#100e08","#9c7a14"),("ดำเขียว","#0a120d","#2f8552"),
    ("ดำน้ำเงิน","#0a0e18","#3a63c4"),("ดำม่วง","#100a16","#8a45ad"),("ดำส้ม","#140d07","#b9601a"),("ดำชมพู","#150a10","#b94078"),
    ("ดำฟ้า","#081216","#177f9c"),("เทาแดง","#2b2d30","#b83b42"),("เทาทอง","#2b2d30","#94761f"),("แดงเลือดหมู","#2a0b10","#b0384a")):
    X_THEMES.append((_n,_b,"#232326" if not _n.startswith(("เทา","แดง")) else "#3a3c40" if _n.startswith("เทา") else "#3d151c","#f3efe8",_c))

X_MENU_ADMIN = [("👑 คณะสงฆ์ระดับสูง",[("สมเด็จพระสังฆราช","/x/patriarch"),("ทะเบียนมหาเถรสมาคม","/admin/council"),("แชตและประชุมมหาเถรสมาคม","/x/council")]),
 ("📚 ทะเบียนพระและวัด",[("ทะเบียนพระในวัด","/admin/temple"),("ผู้ดูแลวัด","/admin/temple-admins"),("คำขอจากวัด","/admin/temple-requests"),("สมณศักดิ์","/admin/promotion"),("การลาสิกขา","/admin/defrock"),("มรณภาพ","/admin/deaths"),("เอกสาร","/admin/documents")]),
 ("🪷 บวช ศึกษา พระวินัย",[("การบวช","/admin/ordination"),("พระอุปัชฌาย์","/admin/preceptor"),("ผลงาน","/admin/works"),("การศึกษา","/admin/study"),("บทสวด","/admin/prayers"),("กฎหมาย","/admin/laws"),("พระวินัยธร","/admin/vinaya")]),
 ("📣 ประกาศและการติดต่อ",[("ประกาศระบบ","/admin/system-announcements"),("ประกาศ","/admin/announcement"),("กระดาน","/admin/board"),("นิมนต์","/admin/invitations"),("ร้องเรียน","/admin/complaints"),("ข้อเสนอแนะ","/admin/suggestions"),("ติดต่อ","/admin/contacts"),("พร","/admin/blessing")]),
 ("🎪 กิจกรรมและชุมชน",[("กิจกรรม","/admin/activities"),("งานศพ","/admin/funeral-activities"),("โซเชียล","/admin/social"),("สลาก","/admin/lottery"),("พนักงานสลาก","/admin/lottery-staff")]),
 ("💼 บุคลากรและการเงิน",[("พนักงาน","/admin/employees"),("เงินเดือน","/admin/salary"),("ธนาคาร","/x/bank")]),
 ("🎓 ประกาศนียบัตรและตำแหน่ง",[("ใบประกาศนียบัตรนักธรรมและเปรียญธรรม","/x/cert"),("เพิ่มตำแหน่งพระ","/x/positions")]),
 ("🗂️ ข้อมูล",[("ประวัติและคำขอ (ลบได้)","/x/history"),("สำรองและกู้คืน","/x/backup"),("รายการแบน","/x/bans")]),
 ("⚙️ ระบบเว็บไซต์",[("จัดการเว็บ ชื่อ ธีม รูป","/x/web"),("เปิดปิดช่อง","/x/channels"),("ควบคุมเว็บ","/admin/site-control"),("เกมนอก","/game/"),("จัดการวิดีโอและช่อง","/x/socialadmin"),("รีเซ็ตเว็บ","/x/reset")])]
X_MENU_PUBLIC = [("🪷 คณะสงฆ์",[("มหาเถรสมาคม","/council"),("เข้าสู่ระบบมหาเถรสมาคม / พระสังฆราช","/x/council"),("ทะเบียนวัด","/temples"),("บริการพระสงฆ์","/monks"),("กฎหมาย","/laws"),("บทสวด","/prayers")]),
 ("🛍️ บริการและชุมชน",[("ธนาคาร","/x/bank"),("ตลาด","/store"),("สลาก","/lottery"),("โซเชียล","/social"),("กระดาน","/board"),("ประกาศ","/announcements"),("แมพพระ","/sim/"),("เกมนอก","/game/")])]

def x_menu(groups, top=""):
    h = '<div style="max-width:1000px;margin:14px auto;padding:0 12px">' + top + '<details class="xm"><summary style="cursor:pointer;background:var(--accent,#7a4b24);color:#fff;padding:14px;border-radius:12px;text-align:center">📂 หมวดหมู่</summary>'
    for title, items in groups:
        h += f'<div style="background:var(--paper,#fff);color:var(--ink,#222);border:1px solid var(--line,#ddd);border-radius:14px;padding:12px;margin:10px 0"><h3 style="margin:0 0 8px">{title}</h3><div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:8px">'
        h += "".join(f'<a href="{u}" style="background:var(--accent,#7a4b24);color:#fff;padding:11px;border-radius:9px;text-align:center;text-decoration:none">{t}</a>' for t, u in items) + "</div></div>"
    return h + "</details></div>"

@app.after_request
def x_nav(resp):
    if resp.mimetype != "text/html" or resp.direct_passthrough or resp.status_code >= 300: return resp
    w = x_q("SELECT * FROM x_web")[0]; _, bg, paper, ink, ac = X_THEMES[w["theme"]]
    h = resp.get_data(as_text=True).replace("พระสงฆ์สมไอซ์", str(escape(w["name"])))
    h = h.replace("</style>", f"</style><style>:root{{--bg:{bg};--paper:{paper};--ink:{ink};--accent:{ac};--accent2:{ac};--line:{ac}55;--muted:{ink}aa}}body{{background:{bg};color:{ink}}}section section,main>section{{background-color:transparent}}main section[class='']{{background:{paper}}}input,select,textarea{{background:{paper};color:{ink}}}</style>", 1)
    if w["logo"]:
        h = h.replace("</body>", '<img src="/x/logo" alt="โปรไฟล์เว็บ" style="position:absolute;top:8px;right:8px;width:48px;height:48px;border-radius:50%;object-fit:cover;z-index:1000"></body>')
    menu = ""
    if x_ids() and request.path != "/x/changepw" and "<body" in h:
        h = re.sub(r"(<body[^>]*>)", r'\1<div style="text-align:right;padding:6px 12px"><a href="/x/changepw" style="color:var(--accent,#7a4b24)">🔑 เปลี่ยนรหัส</a></div>', h, 1)
    if request.path == "/admin" and session.get("role") == "admin":
        on = x_open("sim"); n = x_q("SELECT COUNT(*) c FROM admin_notifications WHERE is_read=0")[0]["c"]
        top = (f'<form method="post" action="/x/channels"><input type="hidden" name="_csrf" value="{csrf_token()}"><input type="hidden" name="k" value="sim">'
               f'<button style="width:100%;padding:16px;font-size:1.1rem;border:0;border-radius:12px;color:#fff;background:{"#2e6b43" if on else "#9a3c32"}">🗺️ แมพพระ: {"เปิดอยู่ (กดเพื่อปิด)" if on else "ปิดอยู่ (กดเพื่อเปิด)"}</button></form>'
               f'<p><a href="/admin/notifications">🔔 การแจ้งเตือน ({n})</a></p>' + ('' if x_q("SELECT 1 FROM x_cfg WHERE k='adminpw'") else '<p style="background:#fde8e8;color:#8a1f1f;padding:10px;border-radius:10px">⚠️ รหัสแอดมินยังเป็นค่าเริ่มต้น กรุณา <a href="/x/changepw">เปลี่ยนรหัส</a> ทันที</p>'))
        menu = x_menu(X_MENU_ADMIN, top)
    elif request.path == "/":
        who = x_q("SELECT chief FROM x_members WHERE name=?", (session.get("xm", ""),))
        btn = "" if session.get("role") == "admin" or who else '<a href="/x/council" style="display:block;text-align:center;background:#9a7417;color:#fff;padding:15px;border-radius:12px;margin:10px 0;text-decoration:none;font-size:1.1rem">👑 เข้าสู่ระบบพระสังฆราช / มหาเถรสมาคม</a>'
        if who: btn = '<a href="/x/council" style="display:block;text-align:center;background:#9a7417;color:#fff;padding:15px;border-radius:12px;margin:10px 0;text-decoration:none">🏛️ กลับไประบบมหาเถรสมาคม</a>'
        menu = x_menu(X_MENU_ADMIN if session.get("role") == "admin" else X_MENU_PUBLIC, btn)
    if menu:
        i = h.find("<section"); h = h[:i] + menu + h[i:] if i >= 0 else h.replace("</body>", menu + "</body>")
    if request.path == "/admin":
        h = h.replace("</body>", "<script>document.querySelectorAll('section a[href^=\\'/admin/\\']').forEach(a=>{if(!a.closest('.xm')&&a.getAttribute('href')!='/admin/notifications')a.style.display='none'})</script></body>")
    if request.path == "/preceptor" and session.get("role") in ("preceptor", "admin"):
        h = h.replace("</body>", X_ALIAS_JS + "</body>")
    if request.path == "/social":
        h = h.replace("</body>", X_SOCIAL_JS + "</body>")
    if request.path == "/social/create":
        h = h.replace("</body>", X_VIDEO_JS + "</body>")
    if request.path in ("/temples", "/council"):
        rows = x_q("SELECT name, GROUP_CONCAT(title, ', ') t FROM x_pos GROUP BY name")
        if rows:
            h = h.replace("</body>", '<section style="max-width:1000px;margin:auto;padding:12px"><h2>ตำแหน่งของพระแต่ละรูป</h2>' + "".join(f"<p><b>{escape(r['name'])}</b>: {escape(r['t'])}</p>" for r in rows) + "</section></body>")
    resp.set_data(h); return resp

@app.route("/x/web", methods=["GET", "POST"])
@admin_required
def x_web():
    if request.method == "POST":
        require_csrf(); f = request.form
        if not x_admin_ok(f.get("adminpw", "")): flash("รหัสแอดมินไม่ถูกต้อง ไม่มีการเปลี่ยนแปลง")
        else:
            t = f.get("theme", 0, type=int); name = f.get("name", "").strip()[:60]
            if name and 0 <= t < len(X_THEMES): x_q("UPDATE x_web SET name=?,theme=?", (name, t))
            up = request.files.get("logo")
            if up and up.filename:
                ext = up.filename.rsplit(".", 1)[-1].lower()
                if ext in ("png", "jpg", "jpeg", "webp", "gif"):
                    fn = "logo_" + secrets.token_hex(6) + "." + ext; up.save(os.path.join(X_DIR, fn)); x_q("UPDATE x_web SET logo=?", (fn,))
                else: flash("รองรับเฉพาะไฟล์รูปภาพ")
            flash("บันทึกแล้ว")
        return redirect(url_for("x_web"))
    return x_page("จัดการเว็บไซต์", """<section><form method=post enctype=multipart/form-data>""" + T + """<label>ชื่อเว็บ</label><input name=name value="{{w.name}}" required><label>ธีม ({{th|length}} แบบ)</label><select name=theme>{% for x in th %}<option value={{loop.index0}} {{'selected' if loop.index0==w.theme}}>{{x[0]}}</option>{% endfor %}</select><label>รูปโปรไฟล์เว็บ/คณะสงฆ์</label><input type=file name=logo accept="image/*"><label>ยืนยันด้วยรหัสแอดมิน</label><input type=password name=adminpw required><button>บันทึก</button></form></section>""", w=x_q("SELECT * FROM x_web")[0], th=X_THEMES)

@app.get("/x/logo")
def x_logo():
    fn = x_q("SELECT logo FROM x_web")[0]["logo"]
    if not fn: abort(404)
    return send_from_directory(X_DIR, fn)

@app.route("/x/patriarch", methods=["GET", "POST"])
@admin_required
def x_patriarch():
    if request.method == "POST":
        require_csrf(); f = request.form
        name, why, pw = f.get("name", ""), f.get("why", "").strip(), f.get("pw", "")
        un = f.get("username", "").strip()
        m = x_q("SELECT * FROM temples WHERE name=?", (name,))
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{4,30}", un): flash("ชื่อผู้ใช้ต้องเป็นภาษาอังกฤษ ตัวเลข _ . - ยาว 4-30 ตัว")
        elif x_q("SELECT 1 FROM x_members WHERE username=? AND name<>?", (un, name)): flash("ชื่อผู้ใช้นี้มีคนใช้แล้ว")
        elif not m or not why or len(pw) < 8 or pw != f.get("pw2"): flash("กรอกให้ครบ และรหัสสองช่องต้องตรงกัน")
        else:
            x_q("UPDATE x_members SET chief=0"); x_setpw(name, pw); x_q("UPDATE x_members SET chief=1, username=? WHERE name=?", (un, name))
            x_q("UPDATE council SET position='กรรมการมหาเถรสมาคม' WHERE position='สมเด็จพระสังฆราช'")
            x_q("INSERT INTO council(royal_name,active_date,temple,details,position,created_at) VALUES(?,?,?,?,?,?)", (name, now()[:10], m[0]["temple"], f"สถาปนาเมื่อ {now()} โดย พระมหากษัตริย์\nเหตุผล: {why}", "สมเด็จพระสังฆราช", now()))
            flash("สถาปนาสมเด็จพระสังฆราชแล้ว")
        return redirect(url_for("x_patriarch"))
    return x_page("สมเด็จพระสังฆราช", """<section>ปัจจุบัน: {{cur[0].name + ' (ชื่อผู้ใช้ ' + cur[0].username + ')' if cur else 'ยังไม่ได้สถาปนา'}}</section><section><form method=post>""" + T + """<select name=name required>{% for p in monks %}<option>{{p.name}}</option>{% else %}<option value="">ยังไม่มีรายชื่อพระ เพิ่มในทะเบียนพระก่อน</option>{% endfor %}</select><textarea name=why placeholder="เหตุผล" required></textarea><input name=username placeholder="ชื่อผู้ใช้สำหรับเข้าสู่ระบบ (อังกฤษ/ตัวเลข)" autocomplete=off required><input type=password name=pw autocomplete=new-password placeholder="ตั้งรหัส" required><input type=password name=pw2 autocomplete=new-password placeholder="พิมพ์รหัสอีกครั้ง" required><button>สถาปนา</button></form></section>""", cur=x_q("SELECT name, username FROM x_members WHERE chief=1"), monks=x_q("SELECT DISTINCT name FROM temples ORDER BY name"))

# ===================== จัดการช่อง + รวมระบบจำลองวัด (wat_sim.py) =====================
from werkzeug.middleware.dispatcher import DispatcherMiddleware
import types
SIM_SOURCE = r"""# ===== บันทึกไฟล์นี้เป็น app.py =====
# ติดตั้ง:  pip install flask
# รัน:      python app.py   แล้วเปิด http://localhost:5000
# แอดมิน:  user = admin   รหัส = 1234  (แก้ได้ที่ ADMIN ด้านล่าง)
from flask import Flask, request, jsonify, session
import threading, random

app = Flask(__name__)
app.secret_key = 'wat-sim-2026'
app.config['SESSION_COOKIE_NAME'] = 'sim_session'
ADMIN = ('iceet', '1482')
L = threading.Lock()
S = {'title': 'วัดจำลอง', 'themes': {'1': 'gold', '2': 'saffron', '3': 'dusk', '4': 'night'},
     'ev': [], 'id': 0, 'lit': 0, 'p': {'1': {}, '2': {}, '3': {}, '4': {}}}
SEATS = {'1': 100, '2': 8}
EMO = ['🐘', '🪷', '🌙', '💰', '❤️', '🙏', '🌟', '🐉', '🍀', '🕊️', '🐟', '🌸']
TXT = ['ขอให้โชคดี', 'ขอให้ร่ำรวย', 'ขอให้สุขภาพแข็งแรง', 'ขอให้สมหวังในความรัก', 'ขอให้สอบผ่าน',
       'ขอให้ครอบครัวอบอุ่น', 'ขอให้พ้นทุกข์โศก', 'ขอให้ค้าขายร่ำรวย', 'ขอให้เจอคนดี', 'ขอให้ทุกอย่างราบรื่น',
       'ขอขมาพระแม่คงคา', 'ขอให้เงินทองไหลมา', 'ขอให้การงานก้าวหน้า', 'ขอให้มีแต่รอยยิ้ม', 'ขอให้โรคภัยหายไป',
       'ขอให้พ่อแม่อายุยืน', 'ขอให้มีความสุขทุกวัน', 'ขอให้ถูกหวย', 'ขอให้เรียนเก่ง', 'ขอให้เพื่อนรักกัน',
       'ขอให้ปีหน้าดีกว่าเดิม', 'ขอให้เดินทางปลอดภัย', 'ขอให้ใจสงบ', 'ขอให้มีบ้านหลังใหม่', 'ขอให้ได้เจอรักแท้',
       'ขอให้สัตว์เลี้ยงแข็งแรง', 'ขอให้ฝันเป็นจริง', 'ขอให้ผ่านพ้นอุปสรรค', 'ขอให้มีกินมีใช้', 'ขอให้โลกสงบสุข']


def add_ev(sc, a, n, **k):
    S['id'] += 1
    S['ev'].append(dict(id=S['id'], sc=sc, a=a, n=n, **k))
    S['ev'] = S['ev'][-150:]


@app.post('/api/login')
def login():
    d = request.json or {}
    if (d.get('u'), d.get('p')) == ADMIN:
        session['a'] = 1
        return jsonify(ok=1)
    return jsonify(ok=0, msg='ชื่อหรือรหัสผ่านไม่ถูกต้อง')


@app.post('/api/logout')
def logout():
    session.pop('a', None); session.pop('ab', None)
    return jsonify(ok=1)


@app.get('/api/me')
def me():
    return jsonify(a=bool(session.get('a') or session.get('ab')))


@app.post('/api/settings')
def settings():
    if not session.get('a'):
        return jsonify(ok=0, msg='ไม่มีสิทธิ์'), 403
    d = request.json or {}
    with L:
        S['title'] = (d.get('title') or S['title'])[:40]
        S['themes'].update({k: v for k, v in (d.get('themes') or {}).items() if k in S['themes']})
    return jsonify(ok=1)


@app.post('/api/act')
def act():
    if not (session.get('a') or session.get('ab')):
        return jsonify(ok=0, msg='ไม่มีสิทธิ์'), 403
    d = request.json or {}
    sc, a, n = str(d.get('scene')), d.get('act'), (d.get('name') or '').strip()[:20]
    if sc not in S['p'] or not n:
        return jsonify(ok=0, msg='ข้อมูลไม่ครบ')
    with L:
        P, ex = S['p'][sc], {}
        if a == 'enter':
            if n in P:
                return jsonify(ok=0, msg='ชื่อนี้มีอยู่แล้ว')
            if sc in SEATS:
                used = {v['seat'] for v in P.values()}
                free = [i for i in range(SEATS[sc]) if i not in used]
                if not free:
                    return jsonify(ok=0, msg='ที่นั่งเต็มแล้ว')
                P[n] = {'seat': free[0]}
                ex['seat'] = free[0]
            else:
                P[n] = {'seat': -1}
        elif a == 'loy':
            P.pop(n, None)
            P[n] = {'seat': -1}
            while len(P) > 60:
                P.pop(next(iter(P)))
            ex['wish'] = random.choice(EMO) + ' ' + random.choice(TXT)
        else:
            if n not in P:
                return jsonify(ok=0, msg='ไม่พบชื่อนี้')
            if a in ('exit', 'home'):
                ex['seat'] = P[n]['seat']
                del P[n]
            elif a == 'light':
                S['lit'] = min(S['lit'] + 1, 12)
        add_ev(sc, a, n, **ex)
    return jsonify(ok=1)


@app.get('/api/poll')
def poll():
    since = int(request.args.get('since', -1))
    with L:
        ev = [e for e in S['ev'] if e['id'] > since] if since >= 0 else []
        return jsonify(id=S['id'], ev=ev, title=S['title'], themes=S['themes'], p=S['p'], lit=S['lit'])


@app.get('/')
def index():
    return HTML


HTML = r'''<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>วัดจำลอง</title>
<link href="https://fonts.googleapis.com/css2?family=Mitr:wght@300;400;500&display=swap" rel="stylesheet">
<style>
:root{--a:#f5c542;--b1:#3b2a05;--b2:#120b01}
*{box-sizing:border-box;margin:0}
body{font-family:'Mitr',sans-serif;color:#fff;min-height:100vh;background:radial-gradient(circle at 50% 20%,var(--b1),var(--b2) 75%);background-attachment:fixed;overflow-x:hidden}
section{display:none;min-height:100vh;padding:70px 16px 24px;flex-direction:column;align-items:center}
section.on{display:flex}
#v0{justify-content:center;text-align:center;gap:14px}
#v0 .hi{font-size:clamp(46px,9vw,110px);color:var(--a);text-shadow:0 0 40px var(--a);animation:fl 3s ease-in-out infinite}
#v0 h1{font-weight:300;font-size:clamp(22px,4vw,44px);letter-spacing:2px}
@keyframes fl{50%{transform:translateY(-10px)}}
.btn{background:linear-gradient(135deg,var(--a),#fff6);border:0;color:#201400;padding:12px 26px;border-radius:40px;font:500 17px Mitr;cursor:pointer;box-shadow:0 6px 24px #0008;transition:.2s}
.btn:hover{transform:translateY(-3px) scale(1.04)}
.btn.s{padding:7px 16px;font-size:14px}
#bar{position:fixed;left:0;right:0;top:0;z-index:20;background:#140a0aee;border-bottom:3px solid var(--a);padding:12px;display:flex;gap:8px;flex-wrap:wrap;justify-content:center;align-items:center;transform:translateY(-100%);transition:.35s}
#bar.on{transform:none}
#tab{position:fixed;top:0;left:50%;margin-left:-35px;width:70px;height:7px;background:#e11;border-radius:0 0 8px 8px;z-index:25;cursor:pointer;box-shadow:0 0 12px #f33}
#bar.on+#tab{top:var(--bh,70px)}
input,select{background:#fff1;border:1px solid #fff5;color:#fff;border-radius:10px;padding:8px 12px;font:15px Mitr;outline:0}
option{color:#000}
#menu{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:20px;width:min(980px,100%);margin-top:20px}
.card{background:linear-gradient(160deg,#fff2,#fff0);border:1px solid #fff3;border-radius:22px;padding:30px 16px;text-align:center;cursor:pointer;transition:.25s;backdrop-filter:blur(6px)}
.card:hover{transform:translateY(-8px);border-color:var(--a);box-shadow:0 12px 40px #0008,0 0 30px var(--a)}
.card b{font-size:56px;display:block}.card span{font-size:20px}
h2{color:var(--a);font-weight:400;margin:6px 0}
#stage{display:flex;gap:14px;width:min(1240px,100%);flex-wrap:wrap;justify-content:center}
#cv{width:min(960px,100%);aspect-ratio:16/9;border-radius:20px;border:3px solid var(--a);box-shadow:0 0 40px #000a;background:#000}
#ros{width:230px;max-height:540px;overflow:auto;background:#0007;border:1px solid #fff3;border-radius:16px;padding:12px}
#ros div{padding:5px 8px;border-radius:8px;font-size:14px;margin:3px 0;background:#fff1}
#ctl{display:flex;gap:10px;margin-top:14px;flex-wrap:wrap;justify-content:center}
#ov{position:fixed;inset:0;background:#000b;display:none;align-items:center;justify-content:center;z-index:50}
#ov.on{display:flex}
#bx{background:#1a1208;border:2px solid var(--a);border-radius:20px;padding:24px;display:flex;flex-direction:column;gap:12px;min-width:270px}
#toast{position:fixed;bottom:24px;left:50%;transform:translateX(-50%);background:#c22;padding:10px 22px;border-radius:30px;z-index:60;display:none}
</style></head><body>
<div id="bar"></div><div id="tab"></div>
<section id="v0" class="on"><div class="hi">สวัสดี</div><h1 id="t0"></h1><button class="btn" id="go">เข้าสู่ระบบ</button></section>
<section id="v1"><h2 id="t1" style="font-size:34px"></h2><div id="menu"></div></section>
<section id="v2"><div style="display:flex;gap:12px;align-items:center;margin-bottom:10px"><button class="btn s" id="back">⬅ เมนู</button><h2 id="t2"></h2></div>
<div id="stage"><canvas id="cv" width="960" height="540"></canvas><div id="ros"></div></div><div id="ctl"></div></section>
<div id="ov"><div id="bx"></div></div><div id="toast"></div>
<script>
const $=s=>document.querySelector(s),cv=$('#cv'),g=cv.getContext('2d'),W=960,H=540;
const api=(u,b)=>fetch('/sim'+u,b?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)}:{}).then(r=>r.json());
const TH={gold:['ทอง','#f5c542','#3b2a05','#120b01','#ffcf4a'],red:['แดง','#ff4d4d','#4a0a0a','#160303','#ff2a2a'],black:['ดำ','#bbb','#1c1c1c','#050505','#000'],white:['ขาว','#fff','#5a6070','#262a35','#fff'],saffron:['ส้มจีวร','#ff8a1f','#4a2205','#150a02','#ff8a1f'],green:['เขียว','#4fd18b','#0b3a26','#03140d','#2fd27a'],blue:['ฟ้า','#5aa8ff','#0b2748','#030c18','#3d8bff'],purple:['ม่วง','#b57bff','#2c1450','#0d0618','#9b5cff'],pink:['ชมพู','#ff7eb6','#4a1230','#16040e','#ff6aa8'],night:['ราตรี','#8fa8ff','#0c1330','#02050f','#3050b0'],dusk:['พลบค่ำ','#ff9a5a','#3d1f3a','#120714','#ff7a40']};
const SCN=['','พระอุโบสถ','ถวายสังฆทาน','เผาศพ (เมรุ)','ลอยกระทง'],IC=['','🛕','🪷','🔥','🏮'];
const BT={1:[['🙏 คนเข้าโบสถ์','enter','n'],['🕯️ จุดธูปจุดเทียน','light','p'],['🚪 ออกโบสถ์','exit','p']],2:[['🧘 คนเข้าศาลา','enter','n'],['🪣 ถวายสังฆทาน','give','p'],['🚪 ออกศาลา','exit','p']],3:[['🪑 คนเข้าเก้าอี้','enter','n'],['🌼 วางดอกไม้จันทน์','flower','p'],['🏠 คนกลับบ้าน','home','p']],4:[['🏮 ซื้อกระทงและไปลอย','loy','n']]};
let me=false,ST={p:{1:{},2:{},3:{},4:{}},themes:{},title:'',lit:0},lastId=-1,sc=0,chars=[],T=0,gifts=0,flw=0,krats=[],lit=0,sig='',tint='#fff';
const show=v=>{document.querySelectorAll('section').forEach((s,i)=>s.classList.toggle('on',i==v))};
function toast(m){const t=$('#toast');t.textContent=m;t.style.display='block';setTimeout(()=>t.style.display='none',2200)}
function ask(title,kind,ok){const names=Object.keys(ST.p[sc]);$('#bx').innerHTML=`<h2>${title}</h2>`+(kind=='n'?'<input id=q maxlength=20 placeholder="ชื่อตัวละคร" autofocus>':`<select id=q>${names.map(n=>`<option>${n}</option>`).join('')}</select>`)+'<div style="display:flex;gap:8px;justify-content:center"><button class="btn s" id=ok>ตกลง</button><button class="btn s" id=no style="background:#555;color:#fff">ยกเลิก</button></div>';
 if(kind!='n'&&!names.length){toast('ยังไม่มีรายชื่อ ให้เพิ่มคนก่อน');return}
 $('#ov').classList.add('on');const q=$('#q');q.focus();const go=()=>{const v=q.value.trim();if(!v)return;$('#ov').classList.remove('on');ok(v)};
 $('#ok').onclick=go;q.onkeydown=e=>e.key=='Enter'&&go();$('#no').onclick=()=>$('#ov').classList.remove('on')}
// ---------- แถบแอดมิน ----------
function bar(){const b=$('#bar');
 if(!me)b.innerHTML='<b style="color:var(--a)">เข้าสู่ระบบหลังบ้าน</b><input id=u placeholder="ชื่อผู้ใช้"><input id=pw type=password placeholder="รหัสผ่าน"><button class="btn s" id=li>เข้าสู่ระบบ</button>';
 else b.innerHTML=`<b style="color:var(--a)">⚙️ ผู้ดูแล</b><input id=ti value="${ST.title}" maxlength=40>`+[1,2,3,4].map(i=>`<label style="font-size:13px">${IC[i]}<select id=th${i}>${Object.entries(TH).map(([k,v])=>`<option value=${k} ${ST.themes[i]==k?'selected':''}>${v[0]}</option>`).join('')}</select></label>`).join('')+'<button class="btn s" id=sv>บันทึก</button><button class="btn s" id=lo style="background:#777;color:#fff">ออกจากระบบ</button>';
 document.documentElement.style.setProperty('--bh',b.offsetHeight+'px');
 if(!me){$('#li').onclick=async()=>{const r=await api('/api/login',{u:$('#u').value,p:$('#pw').value});if(r.ok){me=true;bar();ctl()}else toast(r.msg)}}
 else{$('#sv').onclick=async()=>{await api('/api/settings',{title:$('#ti').value,themes:{1:$('#th1').value,2:$('#th2').value,3:$('#th3').value,4:$('#th4').value}});toast('บันทึกแล้ว ✔')};
  $('#lo').onclick=async()=>{await api('/api/logout',{});me=false;bar();ctl()}}}
$('#tab').onclick=()=>{bar();$('#bar').classList.toggle('on')};
function ctl(){$('#ctl').innerHTML=me&&sc?BT[sc].map((b,i)=>`<button class="btn" data-i=${i}>${b[0]}</button>`).join(''):'';
 $('#ctl').querySelectorAll('button').forEach(el=>el.onclick=()=>{const b=BT[sc][el.dataset.i];ask(b[0],b[2],async n=>{const r=await api('/api/act',{scene:sc,act:b[1],name:n});if(!r.ok)toast(r.msg)})})}
$('#go').onclick=()=>show(1);$('#back').onclick=()=>{sc=0;show(1);ctl()};
$('#menu').innerHTML=[1,2,3,4].map(i=>`<div class=card data-i=${i}><b>${IC[i]}</b><span>${SCN[i]}</span></div>`).join('');
document.querySelectorAll('.card').forEach(c=>c.onclick=()=>{sc=+c.dataset.i;$('#t2').textContent=IC[sc]+' '+SCN[sc];show(2);theme();build();ctl();roster(true)});
function theme(){const t=TH[ST.themes[sc||1]]||TH.gold,r=document.documentElement.style;r.setProperty('--a',t[1]);r.setProperty('--b1',t[2]);r.setProperty('--b2',t[3]);tint=t[4]}
function roster(f){const P=ST.p[sc]||{},s=JSON.stringify(P);if(!f&&s==sig)return;sig=s;const k=Object.keys(P);$('#ros').innerHTML=`<h2 style="font-size:18px">👥 รายชื่อ (${k.length})</h2>`+k.map((n,i)=>`<div>${i+1}. ${n}${P[n].seat>=0?` <small style="opacity:.6">ที่ ${P[n].seat+1}</small>`:''}</div>`).join('')}
// ---------- ตัวละคร ----------
const A={rest:[.1,.15,-.1,.15],lap:[.4,1.4,.5,1.4],wai:[.5,2.6,.5,2.6],carry:[.7,1.4,.7,1.4],raise:[2.5,3,2.5,3],fwd:[1.2,1.57,1.3,1.57],put:[1.4,1.6,1.4,1.6],reach:[1,1.9,1,1.9],tap:[1.5,1.57,0,.2]},LG={stand:[0,0,0,0],sit:[1.45,-1.3,1.5,1.6],kneel:[1.5,-1.4,1.5,-1.4]};
const pz=s=>{const[a,l,n]=s.split('/');return[+n,...A[a],...LG[l],l=='stand'?0:26]};
const hs=s=>[...s].reduce((a,c)=>(a*31+c.charCodeAt(0))>>>0,7);
function mk(n,x,y,o={}){const h=hs(n),base=o.base||'rest/stand/0',c={n,x,y,dir:1,ph:0,base,tgt:base,cur:pz(base),q:[],w:0,say:null,sayT:0,h:null,mv:0,shirt:`hsl(${h%360},65%,55%)`,pants:`hsl(${(h*7)%360},40%,28%)`,skin:['#f3c9a0','#e0ac80','#c68a5c'][h%3],hair:['#2a1a10','#111','#5a3a1a'][h%3],...o};chars.push(c);return c}
function upd(c,dt){if(c.sayT>0&&(c.sayT-=dt)<=0)c.say=null;c.mv=0;if(c.w>0)c.w-=dt;
 else for(let i=0;i<9&&c.q.length&&c.w<=0;i++){const s=c.q[0],k=s[0];
  if(k=='walk'){const dx=s[1]-c.x,dy=s[2]-c.y,d=Math.hypot(dx,dy),sp=(s[3]||100)*dt;if(d<=sp){c.x=s[1];c.y=s[2];c.q.shift()}else{c.x+=dx/d*sp;c.y+=dy/d*sp;if(Math.abs(dx)>1)c.dir=dx>0?1:-1;c.ph+=sp*.1;c.mv=1;break}}
  else{c.q.shift();if(k=='pose'){c.tgt=s[1];c.w=s[2]}else if(k=='say'){c.say=s[1];c.sayT=s[2]}else if(k=='wait')c.w=s[1];else if(k=='do')s[1](c);else if(k=='hold')c.h=s[1]}}
 if(!c.q.length&&c.w<=0&&!c.mv)c.tgt=c.base}
const dsc=y=>Math.max(.5,Math.min(1.1,.55+.5*(y-200)/340))*(sc==1?.8:1);
function seg(x,y,a,l){return[x+Math.sin(a)*l,y+Math.cos(a)*l]}
function ln(a,b,w,col){g.strokeStyle=col;g.lineWidth=w;g.lineCap='round';g.beginPath();g.moveTo(a[0],a[1]);g.lineTo(b[0],b[1]);g.stroke()}
function drawC(c){const s=dsc(c.y);let tg=pz(c.tgt);if(c.mv){const w=Math.sin(c.ph);tg=[.06,-w*.6,.3,w*.6,.3,w*.6,w*.6-Math.max(0,-w)*.7,-w*.6,-w*.6-Math.max(0,w)*.7,0]}
 const p=c.cur;for(let i=0;i<10;i++)p[i]+=(tg[i]-p[i])*(c.mv?.3:.14);
 const robe=c.monk,sh=robe?'#e8761a':c.shirt,pn=robe?'#d9660f':c.pants,hipH=32-p[9],lean=p[0]+Math.sin(T*2+c.ph)*.015,hip=[0,-hipH],top=[hip[0]+Math.sin(lean)*26,hip[1]-Math.cos(lean)*26];
 g.save();g.translate(c.x,c.y);g.scale(c.dir*s,s);g.fillStyle='#0004';g.beginPath();g.ellipse(0,0,18,5,0,0,7);g.fill();
 const leg=(t,sa,col)=>{const k=seg(hip[0],hip[1],t,16),f=seg(k[0],k[1],sa,16);ln(hip,k,8,col);ln(k,f,7,col);g.fillStyle='#222';g.beginPath();g.arc(f[0]+2,f[1],4,0,7);g.fill()};
 const sd=[top[0],top[1]+4],arm=(a,f,col)=>{const e=seg(sd[0],sd[1],a,13),h=seg(e[0],e[1],f,12);ln(sd,e,6,col);ln(e,h,5,c.skin);return h};
 leg(p[7],p[8],pn);arm(p[3],p[4],sh);ln(hip,top,13,sh);if(robe)ln([hip[0],hip[1]],[top[0]-3,top[1]],15,'#e8761a');
 leg(p[5],p[6],pn);const hd=arm(p[1],p[2],sh);
 const hc=[top[0]+Math.sin(lean)*10,top[1]-Math.cos(lean)*10];g.fillStyle=c.skin;g.beginPath();g.arc(hc[0],hc[1],9,0,7);g.fill();
 if(!robe){g.fillStyle=c.hair;g.beginPath();g.arc(hc[0]-1,hc[1]-1,9.5,Math.PI*.9,Math.PI*2.1);g.fill()}
 g.fillStyle='#222';g.beginPath();g.arc(hc[0]+4,hc[1],1.4,0,7);g.fill();
 if(c.h){g.save();g.translate(hd[0],hd[1]);g.scale(c.dir,1);if(c.h=='sang'){g.fillStyle='#ffd23a';g.fillRect(-9,-8,18,14);g.fillStyle='#e33';g.fillRect(-10,-11,20,4);g.fillRect(-2,-8,4,14)}else{g.font='18px serif';g.textAlign='center';g.fillText(c.h=='flow'?'💐':'🪷',0,4)}g.restore()}
 g.restore();
 const ty=c.y-70*s-(Math.cos(p[0])<.5?-26*s:0);g.font='500 12px Mitr';g.textAlign='center';const tw=g.measureText(c.n).width+12;g.fillStyle='#000a';g.beginPath();g.roundRect(c.x-tw/2,ty-13,tw,17,8);g.fill();g.fillStyle='#fff';g.fillText(c.n,c.x,ty)
 if(c.say){g.font='500 14px Mitr';const w=g.measureText(c.say).width+18,y=ty-22;g.fillStyle='#fffffff0';g.beginPath();g.roundRect(c.x-w/2,y-18,w,26,10);g.fill();g.beginPath();g.moveTo(c.x-5,y+8);g.lineTo(c.x,y+15);g.lineTo(c.x+5,y+8);g.fill();g.fillStyle='#222';g.fillText(c.say,c.x,y)}}
// ---------- ฉาก ----------
const lg=(y0,y1,a,b)=>{const q=g.createLinearGradient(0,y0,0,y1);q.addColorStop(0,a);q.addColorStop(1,b);return q};
const R=(x,y,w,h,f)=>{g.fillStyle=f;g.fillRect(x,y,w,h)},poly=(pts,f)=>{g.fillStyle=f;g.beginPath();pts.forEach((p,i)=>i?g.lineTo(p[0],p[1]):g.moveTo(p[0],p[1]));g.fill()};
const E=(t,x,y,sz)=>{g.font=sz+'px serif';g.textAlign='center';g.fillText(t,x,y)};
const seat=i=>sc==1?[i%20<10?100+(i%20)*34:554+(i%20-10)*34,355+Math.floor(i/20)*28]:[230+i*58,440];
function flame(x,y){const f=Math.sin(T*14+x)*2;g.fillStyle='#ffb02e';g.beginPath();g.ellipse(x,y-6,3,7+f/2,0,0,7);g.fill();g.fillStyle='#fff3a0';g.beginPath();g.ellipse(x,y-4,1.5,3.5,0,0,7);g.fill();const r=g.createRadialGradient(x,y-6,0,x,y-6,22);r.addColorStop(0,'#ffcf5a55');r.addColorStop(1,'#0000');g.fillStyle=r;g.fillRect(x-22,y-28,44,44)}
function bg1(){R(0,0,W,300,lg(0,300,'#5a2410','#c98a3a'));
 [40,740].forEach(x=>{R(x,60,180,170,'#e9c46a');R(x+8,68,164,154,lg(68,222,'#1d4e89','#0b2447'));g.fillStyle='#f4d35e';g.beginPath();g.arc(x+90,130,26,0,7);g.fill();R(x+25,170,130,8,'#e76f51');R(x+45,185,90,8,'#2a9d8f')});
 R(0,300,W,240,lg(300,540,'#8a5a2b','#3a2410'));for(let i=0;i<14;i++){g.strokeStyle='#0003';g.beginPath();g.moveTo(480+(i-7)*18,300);g.lineTo(480+(i-7)*90,540);g.stroke()}
 poly([[445,300],[515,300],[570,540],[390,540]],'#9b1c1c');R(0,0,40,540,'#7a2e12');R(920,0,40,540,'#7a2e12');
 const r=g.createRadialGradient(480,170,10,480,170,170);r.addColorStop(0,'#ffe58a99');r.addColorStop(1,'#0000');g.fillStyle=r;g.fillRect(300,0,360,340);
 R(380,270,200,30,'#d4a017');R(400,250,160,22,'#f2c14e');poly([[420,250],[540,250],[560,170],[400,170]],'#e8b923');g.fillStyle='#f4c430';g.beginPath();g.arc(480,140,30,0,7);g.fill();poly([[470,112],[480,85],[490,112]],'#ffd75e');R(440,170,80,24,'#e8b923');
 g.strokeStyle='#fff7';g.lineWidth=3;g.beginPath();g.arc(480,140,52,0,7);g.stroke();E('☸️',480,244,18);
 R(255,285,110,12,'#6b3b12');R(600,285,110,12,'#6b3b12');for(let i=0;i<12;i++){const x=262+i*9;R(x,277,4,10,'#fff');if(i<lit)flame(x+2,277)}
 for(let i=0;i<9;i++){R(612+i*11,262,2,26,'#7a3b10');g.fillStyle='#ff5a1f';g.fillRect(612+i*11,260,2,3)}
 g.fillStyle='#ffe8a0';g.font='13px Mitr';g.textAlign='center';g.fillText('รางเทียน',310,314);g.fillText('รางธูป',655,314);
 const q=g.createLinearGradient(0,500,0,540);q.addColorStop(0,'#0000');q.addColorStop(1,'#ffe9a066');R(380,500,200,40,q)}
function bg2(){R(0,0,W,300,lg(0,300,'#87c7ef','#f4e7c0'));poly([[0,150],[480,10],[960,150]],'#8b1e1e');poly([[0,150],[480,25],[960,150],[960,165],[0,165]],'#c0392b');R(0,160,W,8,'#f2c14e');
 [60,330,630,900].forEach(x=>R(x,165,26,170,lg(165,335,'#b88a4a','#6b4a1d')));
 R(0,330,W,210,lg(330,540,'#e9dcc0','#b49a6c'));for(let i=0;i<10;i++){g.strokeStyle='#0002';g.beginPath();g.moveTo(0,330+i*22);g.lineTo(W,330+i*22);g.stroke()}
 R(680,300,250,34,'#7a1f1f');R(690,296,230,8,'#f2c14e');
 R(70,380,100,40,'#8a5a2b');for(let i=0;i<3;i++){g.save();g.translate(95+i*28,375);g.fillStyle='#ffd23a';g.fillRect(-9,-8,18,14);g.fillStyle='#e33';g.fillRect(-10,-11,20,4);g.restore()}
 g.fillStyle='#fff';g.font='14px Mitr';g.textAlign='center';g.fillText('สังฆทาน',120,445);
 for(let i=0;i<8;i++){const[x,y]=seat(i);R(x-14,y-2,28,8,'#6b3b12')}
 for(let i=0;i<gifts;i++){g.save();g.translate(715+(i%4)*24,395+Math.floor(i/4)*14);g.fillStyle='#ffd23a';g.fillRect(-9,-8,18,14);g.fillStyle='#e33';g.fillRect(-10,-11,20,4);g.restore()}}
function bg3(){R(0,0,W,300,lg(0,300,'#26163d','#f08a4b'));g.fillStyle='#ffe9b0';g.beginPath();g.arc(120,90,28,0,7);g.fill();
 R(0,300,W,240,lg(300,540,'#6d6a68','#33312f'));poly([[430,300],[530,300],[640,540],[320,540]],'#a09a92');for(let i=1;i<9;i++){g.strokeStyle='#0004';g.beginPath();g.moveTo(430-i*12,300+i*26);g.lineTo(530+i*12,300+i*26);g.stroke()}
 R(300,280,360,24,'#cfc8bc');R(330,150,300,135,'#f3ece0');[350,590].forEach(x=>R(x,150,22,135,'#d8cfbf'));
 for(let i=0;i<3;i++){poly([[300+i*40,150-i*38],[660-i*40,150-i*38],[620-i*40,112-i*38],[340+i*40,112-i*38]],i%2?'#f2c14e':'#c0392b')}
 poly([[470,40],[490,40],[480,0]],'#ffd75e');R(477,10,6,50,'#f2c14e');
 R(430,200,100,85,'#120808');const f=g.createRadialGradient(480,260,5,480,260,70);f.addColorStop(0,`rgba(255,${120+Math.sin(T*9)*30},30,.85)`);f.addColorStop(1,'#0000');g.fillStyle=f;g.fillRect(410,180,140,120);
 for(let i=0;i<flw&&i<14;i++)E('🌼',444+(i%7)*12,296-Math.floor(i/7)*10,14)}
function bg4(){R(0,0,W,380,lg(0,380,'#050b24','#1b2a5e'));for(let i=0;i<60;i++){g.fillStyle=`rgba(255,255,255,${.4+.4*Math.sin(T*2+i)})`;g.fillRect((i*137)%W,(i*53)%250,2,2)}
 g.fillStyle='#fff6c8';g.beginPath();g.arc(800,80,34,0,7);g.fill();
 for(let i=0;i<9;i++){const x=(i*113+Math.sin(T*.5+i)*20)%W,y=300-((T*14+i*70)%300);E('🏮',x,y,22)}
 R(0,250,W,130,'#1d3a24');R(20,225,190,20,'#c0392b');for(let i=0;i<8;i++)R(20+i*24,225,12,20,'#fff');R(40,240,150,100,'#6b3b12');for(let i=0;i<6;i++)E('🪷',62+i*24,300,20);g.fillStyle='#ffe8a0';g.font='13px Mitr';g.textAlign='center';g.fillText('ร้านกระทง',115,330);
 R(30,255,0,0,'#000');R(235,250,76,110,'#2a6f9e');R(245,262,56,26,'#111');g.fillStyle='#7cf';g.font='11px Mitr';g.fillText('หยอดเหรียญ',273,279);R(262,305,22,6,'#000');
 R(0,380,W,160,lg(380,540,'#0d4d6b','#04202e'));for(let i=0;i<10;i++){g.strokeStyle=`rgba(255,255,255,${.12+.08*Math.sin(T+i)})`;g.beginPath();g.ellipse(100+i*90,400+(i%4)*35,60,5,0,0,7);g.stroke()}
 krats.forEach(k=>{k.x+=k.v*.016;const y=k.y+Math.sin(T*2+k.x*.03)*3,r=g.createRadialGradient(k.x,y,0,k.x,y,30);r.addColorStop(0,'#ffcf6a99');r.addColorStop(1,'#0000');g.fillStyle=r;g.fillRect(k.x-30,y-30,60,60);E('🪷',k.x,y+6,22);flame(k.x,y-6)});krats=krats.filter(k=>k.x<W+40).slice(-45)}
function shine(){if(sc==3||sc==4||sc==1){}g.globalCompositeOperation='soft-light';g.globalAlpha=.3;g.fillStyle=tint;g.fillRect(0,0,W,H);g.globalAlpha=1;g.globalCompositeOperation='source-over'}
// ---------- เหตุการณ์ ----------
const bow=k=>{const a=[['pose','wai/stand/.05',.6]];for(let i=0;i<k;i++)a.push(['pose','wai/kneel/.05',.7],['pose','fwd/kneel/1.3',.9],['pose','wai/kneel/.05',.5]);a.push(['pose','rest/stand/0',.3]);return a};
const bye=(x,y)=>[['do',c=>c.base='rest/stand/0'],['pose','rest/stand/0',.5],['walk',x,y],['walk',x,590],['do',c=>c.dead=1]];
const SIT=['do',c=>c.base='lap/sit/0'];
function onEv(e){if(e.sc!=sc)return;const n=e.n,c0=chars.find(c=>c.n==n),a=e.a,Q=(c,...s)=>c.q.push(...s),sp=ST.p[sc][n];
 if(sc==1){
  if(a=='enter'){const c=mk(n,480,590),[sx,sy]=seat(e.seat);Q(c,['walk',480,335],...bow(3),['walk',480,sy],['walk',sx,sy],SIT)}
  if(a=='light'&&c0&&sp){const[sx,sy]=seat(sp.seat);Q(c0,['do',c=>c.base='rest/stand/0'],['pose','rest/stand/0',.6],['walk',480,c0.y],['walk',480,335],['walk',330,332],['pose','put/stand/.15',1.1],['do',()=>lit=Math.min(lit+1,12)],['say','🕯️ จุดธูปเทียน',2],['walk',480,328],...bow(3),['walk',480,sy],['walk',sx,sy],SIT)}
  if(a=='exit'&&c0)Q(c0,...bye(480,c0.y))}
 if(sc==2){
  if(a=='enter'){const[sx,sy]=seat(e.seat),c=mk(n,sx,590);Q(c,['walk',sx,sy],SIT)}
  if(a=='give'&&c0&&sp){const[sx,sy]=seat(sp.seat),L=['อิมานิ มะยัง ภันเต','สังฆะทานานิ ภิกขุสังฆัสสะ','โอโณชะยามะ','สาธุ โน ภันเต','ภิกขุสังโฆ อิมานิ สังฆะทานานิ','ปะฏิคคัณหาตุ','อัมหากัง ทีฆะรัตตัง','หิตายะ สุขายะ'],st=[['do',c=>c.base='rest/stand/0'],['pose','rest/stand/0',.6],['walk',sx,500],['walk',130,420],['hold','sang'],['pose','carry/stand/.05',.5],['walk',680,380],['walk',680,352],['pose','carry/kneel/0',.9]];
   L.forEach(t=>st.push(['say',t,2.7],['wait',2.8]));st.push(['pose','raise/kneel/0',1.4],['hold',null],['do',()=>{gifts=Math.min(gifts+1,8);const m=chars.find(c=>c.monk);if(m){m.say='สาธุ ขออนุโมทนา 🙏';m.sayT=3}}],['pose','wai/kneel/.05',1.6],['pose','rest/stand/0',.4],['walk',sx,500],['walk',sx,sy],SIT);Q(c0,...st)}
  if(a=='exit'&&c0)Q(c0,...bye(c0.x,c0.y))}
 if(sc==3){if(a=='flower'){const c=mk(n,200,590);Q(c,['hold','flow'],['walk',480,540],['walk',480,330,75],['walk',480,314],['pose','put/stand/.2',1],['hold',null],['do',()=>flw++],['pose','wai/stand/.05',1.4],['walk',480,540],['walk',700,600],['do',c=>c.dead=1])}
  else toast(a=='enter'?n+' นั่งรอที่เก้าอี้ด้านล่าง':n+' กลับบ้านแล้ว')}
 if(sc==4&&a=='loy'){const c=mk(n,-50,352);Q(c,['walk',65,352],['pose','tap/stand/.1',.35],['pose','tap/stand/.05',.35],['pose','tap/stand/.1',.35],['say','🪙 หยอดเหรียญ',1.2],['walk',215,352],['pose','reach/stand/.3',.6],['hold','krat'],['pose','carry/stand/0',.3],['walk',520,368],['pose','reach/kneel/.6',.9],['do',c=>{krats.push({x:c.x+18,y:400,v:10+Math.random()*8});c.h=null}],['say',e.wish,3.8],['pose','wai/kneel/.1',3.8],['pose','rest/stand/0',.3],['walk',1010,352],['do',c=>c.dead=1])}}
function build(){chars=[];krats=[];gifts=0;flw=0;if(sc==1||sc==2)for(const n in ST.p[sc]){const[x,y]=seat(ST.p[sc][n].seat);mk(n,x,y,{base:'lap/sit/0'})}
 if(sc==2){gifts=0;mk('พระ',800,332,{monk:1,dir:-1,base:'wai/sit/0'})}}
async function tick(){try{const r=await api('/api/poll?since='+lastId);ST=r;$('#t0').textContent=$('#t1').textContent=r.title;document.title=r.title;lit=Math.max(lit,r.lit);
 if(lastId<0){lastId=r.id}else{r.ev.forEach(e=>{lastId=Math.max(lastId,e.id);onEv(e)})}
 if(sc){theme();roster()}}catch(x){}setTimeout(tick,450)}
let lt=0;function loop(t){const dt=Math.min(.05,(t-lt)/1000||0);lt=t;T+=dt;
 if(sc){g.clearRect(0,0,W,H);[0,bg1,bg2,bg3,bg4][sc]();chars=chars.filter(c=>!c.dead);chars.forEach(c=>upd(c,dt));chars.sort((a,b)=>a.y-b.y).forEach(drawC);shine()}requestAnimationFrame(loop)}
api('/api/me').then(r=>{me=r.a;bar()});tick();requestAnimationFrame(loop);
</script></body></html>'''

"""
wat_sim = types.ModuleType('wat_sim')
exec(compile(SIM_SOURCE, 'wat_sim', 'exec'), wat_sim.__dict__)
os.environ["NEXORA_ADMIN_USER"] = ADMIN_USER
os.environ["NEXORA_ADMIN_PASS"] = ADMIN_PASS
os.environ["NEXORA_DB"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nexora_users.db")
GAME_SOURCE = r'''#!/usr/bin/env python3
# NEXORA Multi-Game Lounge: Snooker (Strict Shot Along Aim Guide Line, Full-Screen 360 Orbit After Shot, Cue Hides After Shot & Returns On Your Next Turn, Clean Shot Line, Felt Friction & Standard Scoring), Chess & Checkers (International Rules & Pro Auto-Play), Admin, Auth, Daily Gold Market, Vault & Chat - Flask Edition (Port 5000)
# Run directly: python nexora_snooker_chat.txt  -> http://127.0.0.1:5000
# PythonAnywhere WSGI: import `app` or `application` from this file.

import hashlib
import math
import os
import random
import re
import secrets
import sqlite3
import string
import threading
import time
from flask import Flask, Response, jsonify, request

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "5000"))
DB_PATH = os.environ.get("NEXORA_DB", "nexora_users.db")
ADMIN_USER = os.environ.get("NEXORA_ADMIN_USER", "admin")
ADMIN_PASS = os.environ.get("NEXORA_ADMIN_PASS", "admin1234")

app = Flask(__name__)
application = app

ROOMS = {}
ROOMS_LOCK = threading.Lock()
DB_LOCK = threading.Lock()
SESSIONS = {}

GOLD_MARKET_LOCK = threading.Lock()
GOLD_START_PRICE_PER_BAHT = 50_000.0
GOLD_MAX_PRICE_PER_BAHT = 1_000_000.0
GOLD_MIN_PRICE_PER_BAHT = 10_000.0
GOLD_DAY_SECONDS = 86_400.0  # เปลี่ยนราคาทุกๆ 1 วัน (24 ชั่วโมง)
GOLD_MARKET_STATE = {
    "baht_price": GOLD_START_PRICE_PER_BAHT,
    "last_tick": time.time(),
    "trend": 0.0,
}


def get_live_gold_market():
    """คำนวณราคาทองคำต่อ 1 บาทที่เปลี่ยนทุกๆ 1 วัน เริ่มที่ 50,000 และไม่เกิน 1,000,000 บาท"""
    with GOLD_MARKET_LOCK:
        now = time.time()
        elapsed = max(0.0, now - GOLD_MARKET_STATE["last_tick"])
        if elapsed >= GOLD_DAY_SECONDS:
            days_passed = min(int(elapsed // GOLD_DAY_SECONDS), 365)
            price = GOLD_MARKET_STATE["baht_price"]
            trend = GOLD_MARKET_STATE["trend"]
            for _ in range(days_passed):
                wave = math.sin(now * 0.0001) * 0.025
                shock = random.uniform(-0.085, 0.095)
                trend = trend * 0.5 + (wave + shock) * 0.5
                drift = 0.015 if price < 300_000 else (-0.01 if price > 850_000 else 0.005)
                factor = 1.0 + trend + drift
                price = max(GOLD_MIN_PRICE_PER_BAHT, min(GOLD_MAX_PRICE_PER_BAHT, price * factor))
            GOLD_MARKET_STATE["baht_price"] = round(price, 2)
            GOLD_MARKET_STATE["last_tick"] += days_passed * GOLD_DAY_SECONDS
            GOLD_MARKET_STATE["trend"] = trend

        baht_sell = round(GOLD_MARKET_STATE["baht_price"], 2)
        baht_buy = round(min(GOLD_MAX_PRICE_PER_BAHT, baht_sell * 1.018), 2)
        seconds_until_next_change = max(0.0, GOLD_DAY_SECONDS - (now - GOLD_MARKET_STATE["last_tick"]))
        return {
            "baht_buy": baht_buy,
            "baht_sell": baht_sell,
            "max_baht_price": GOLD_MAX_PRICE_PER_BAHT,
            "start_baht_price": GOLD_START_PRICE_PER_BAHT,
            "interval_seconds": GOLD_DAY_SECONDS,
            "seconds_until_next_change": round(seconds_until_next_change, 1),
            "updated_at": GOLD_MARKET_STATE["last_tick"],
        }


def _hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        120_000
    ).hex()


def init_db():
    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    balance REAL NOT NULL DEFAULT 0.0,
                    is_pro INTEGER NOT NULL DEFAULT 0,
                    is_admin INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                )
            """)
            cols = [r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()]
            if "balance" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN balance REAL NOT NULL DEFAULT 0.0")
            if "is_pro" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN is_pro INTEGER NOT NULL DEFAULT 0")
            if "is_admin" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")

            conn.execute("""
                CREATE TABLE IF NOT EXISTS gold_inventory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL,
                    label TEXT NOT NULL,
                    weight_val REAL NOT NULL,
                    unit TEXT NOT NULL,
                    purity TEXT NOT NULL,
                    stamp_code TEXT NOT NULL,
                    serial_no TEXT NOT NULL,
                    price REAL NOT NULL,
                    created_at REAL NOT NULL
                )
            """)

            adm_row = conn.execute("SELECT id FROM users WHERE username = ?", (ADMIN_USER.lower(),)).fetchone()
            if not adm_row:
                salt = secrets.token_hex(16)
                pw_hash = _hash_password(ADMIN_PASS, salt)
                conn.execute(
                    "INSERT INTO users (username, display_name, salt, password_hash, balance, is_pro, is_admin, created_at) VALUES (?, ?, ?, ?, ?, 1, 1, ?)",
                    (ADMIN_USER.lower(), "ผู้ดูแลระบบ (ADMIN)", salt, pw_hash, 1_000_000.0, time.time())
                )
            else:
                conn.execute("UPDATE users SET is_admin = 1, is_pro = 1 WHERE username = ?", (ADMIN_USER.lower(),))

            conn.commit()
        finally:
            conn.close()


init_db()


def _get_current_user(data=None):
    token = None
    if isinstance(data, dict):
        token = data.get("token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
    if not token:
        return None
    with DB_LOCK:
        sess = SESSIONS.get(token)
        if not sess:
            return None
        username = sess["username"]
        conn = sqlite3.connect(DB_PATH)
        try:
            row = conn.execute(
                "SELECT username, display_name, balance, is_pro, is_admin FROM users WHERE username = ?",
                (username,)
            ).fetchone()
            if not row:
                return None
            return {
                "username": row[0],
                "display_name": row[1],
                "balance": float(row[2] or 0.0),
                "is_pro": bool(row[3]),
                "is_admin": bool(row[4]),
            }
        finally:
            conn.close()


def generate_room_code():
    chars = string.digits + string.ascii_uppercase
    while True:
        code = "".join(random.choices(chars, k=3))
        if code not in ROOMS:
            return code


def create_initial_rack(rule="15"):
    tx, ty, tw, th = 95, 65, 1010, 570
    cx = tx + tw * 0.72
    cy = ty + th / 2.0
    ball_radius = 11
    balls = [{"x": tx + tw * 0.25, "y": cy, "vx": 0.0, "vy": 0.0, "color": "white", "active": True}]
    spots = [
        ("yellow", tx + tw * 0.25, ty + th * 0.25),
        ("green",  tx + tw * 0.25, ty + th * 0.75),
        ("brown",  tx + tw * 0.25, cy),
        ("blue",   tx + tw * 0.50, cy),
        ("pink",   tx + tw * 0.62, cy),
        ("black",  tx + tw * 0.88, cy),
    ]
    for color, bx, by in spots:
        balls.append({"x": bx, "y": by, "vx": 0.0, "vy": 0.0, "color": color, "active": True})
    count = 15 if rule == "15" else (6 if rule == "6" else 0)
    sp = ball_radius * 2.08
    n = 0
    for row in range(5):
        if n >= count:
            break
        for col in range(row + 1):
            if n >= count:
                break
            balls.append({
                "x": cx + row * sp * 0.88,
                "y": cy + (col - row / 2.0) * sp,
                "vx": 0.0,
                "vy": 0.0,
                "color": "red",
                "active": True
            })
            n += 1
    return balls


def create_initial_chess_board():
    return [
        ["bR", "bN", "bB", "bQ", "bK", "bB", "bN", "bR"],
        ["bP"] * 8,
        [""] * 8,
        [""] * 8,
        [""] * 8,
        [""] * 8,
        ["wP"] * 8,
        ["wR", "wN", "wB", "wQ", "wK", "wB", "wN", "wR"],
    ]


def create_initial_checkers_board():
    board = [["" for _ in range(8)] for _ in range(8)]
    for r in range(3):
        for c in range(8):
            if (r + c) % 2 == 1:
                board[r][c] = "bM"
    for r in range(5, 8):
        for c in range(8):
            if (r + c) % 2 == 1:
                board[r][c] = "wM"
    return board


def _cleanup_expired_rooms(now):
    expired = [k for k, v in ROOMS.items() if now - v.get("updated", now) > 7200]
    for k in expired:
        del ROOMS[k]


HTML = r"""<!doctype html>
<html lang="th">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>NEXORA Lounge: International Snooker, Chess, Checkers, Admin, Pro & Chat</title>
<style>
:root{color-scheme:dark;--gold:#e6be63;--gold-soft:rgba(230,190,99,0.22);--panel:#192520;--muted:#b7c9c0;--chalk:#2c82c9;--emerald:#188253}
*{box-sizing:border-box}
body{
 margin:0;
 background:
  radial-gradient(circle at 15% 0%, rgba(230,190,99,0.12), transparent 42%),
  radial-gradient(circle at 85% 10%, rgba(30,150,96,0.18), transparent 45%),
  radial-gradient(ellipse at top,#223830,#0d1412 72%);
 color:#f5f4ed;
 font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
 touch-action:pan-y;
 min-height:100vh;
 -webkit-font-smoothing:antialiased;
}
header{
 padding:12px 18px;
 display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;
 background:linear-gradient(180deg,rgba(20,31,27,0.92),rgba(13,20,18,0.88));
 backdrop-filter:blur(12px);
 border-bottom:1px solid rgba(230,190,99,0.22);
 box-shadow:0 8px 28px rgba(0,0,0,0.45);
 position:sticky;top:0;z-index:120;
}
.brand{
 font-size:clamp(22px,4vw,32px);font-weight:950;letter-spacing:3.5px;
 background:linear-gradient(135deg,#fff0be 0%,#e6be63 45%,#b78420 100%);
 -webkit-background-clip:text;-webkit-text-fill-color:transparent;
 filter:drop-shadow(0 2px 10px rgba(230,190,99,0.25));
}
.sub{font-size:11.5px;color:var(--muted);letter-spacing:0.6px;margin-top:2px}
main{max-width:1200px;margin:auto;padding:14px 14px 86px}

.header-right{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.balance-pill{
 background:linear-gradient(135deg,rgba(56,41,11,0.9),rgba(29,21,6,0.95));
 border:1.5px solid rgba(255,222,135,0.75);color:#ffe8a8;
 padding:6px 14px;border-radius:12px;font-size:13px;font-weight:900;
 box-shadow:0 4px 16px rgba(230,190,99,0.22), inset 0 1px 0 rgba(255,255,255,0.2);
}
.pro-badge{
 background:linear-gradient(135deg,#9333ea,#581c87);
 border:1.5px solid #f0abfc;color:#fdf4ff;
 padding:4px 11px;border-radius:999px;font-size:11px;font-weight:900;
 box-shadow:0 0 14px rgba(217,70,239,0.5);
}
.admin-badge{
 background:linear-gradient(135deg,#dc2626,#7f1d1d);
 border:1.5px solid #fca5a5;color:#fff;
 padding:4px 11px;border-radius:999px;font-size:11px;font-weight:900;
 box-shadow:0 0 12px rgba(239,68,68,0.4);
}
.user-pill{
 background:rgba(20,34,29,0.9);border:1px solid rgba(112,158,136,0.45);color:#dcf7ea;
 padding:5px 12px;border-radius:12px;font-size:13px;font-weight:700;
 display:flex;align-items:center;gap:8px;flex-wrap:wrap;
 box-shadow:0 4px 14px rgba(0,0,0,0.35);
}
.logout-mini-btn{
 background:linear-gradient(135deg,#662424,#431414);border:1px solid #b54c4c;color:#ffdada;
 padding:4px 10px;min-height:28px;border-radius:8px;font-size:11px;font-weight:800;
}
.logout-mini-btn:hover{background:linear-gradient(135deg,#7e2d2d,#541a1a)}

.lobby-box{
 max-width:580px;margin:22px auto;
 background:linear-gradient(165deg,rgba(27,40,35,0.94),rgba(15,23,20,0.96));
 backdrop-filter:blur(14px);
 border:1.5px solid rgba(230,190,99,0.38);
 border-radius:22px;padding:24px;
 box-shadow:0 24px 64px rgba(0,0,0,0.75), inset 0 1px 0 rgba(255,255,255,0.08);
 text-align:center;
}
.lobby-title{
 font-size:23px;font-weight:900;
 background:linear-gradient(135deg,#fff0be,#e6be63);
 -webkit-background-clip:text;-webkit-text-fill-color:transparent;
 margin-bottom:6px;
}
.lobby-desc{font-size:13px;color:var(--muted);margin-bottom:18px;line-height:1.5}
.lobby-section{
 background:rgba(12,19,16,0.82);border:1px solid rgba(92,126,110,0.38);
 border-radius:15px;padding:16px;margin-bottom:14px;
 box-shadow:inset 0 2px 10px rgba(0,0,0,0.35);
}
.code-display{
 font-size:44px;font-weight:900;letter-spacing:10px;color:#fff;
 background:radial-gradient(circle at center,#182722,#090f0d);
 border:2px dashed var(--gold);border-radius:14px;padding:12px;margin:12px 0;font-family:monospace;
 text-shadow:0 0 18px rgba(230,190,99,0.35);
}
.code-input{
 width:168px;text-align:center;font-size:28px;font-weight:900;letter-spacing:8px;text-transform:uppercase;
 background:#090f0d;color:var(--gold);border:2px solid #597567;border-radius:12px;padding:10px;font-family:monospace;
}
.code-input:focus{outline:none;border-color:var(--gold);box-shadow:0 0 14px rgba(230,190,99,0.3)}
.btn-group{display:flex;gap:10px;justify-content:center;flex-wrap:wrap;margin-top:12px}
.status-badge{
 display:inline-block;padding:5px 14px;border-radius:999px;font-size:12px;font-weight:800;
 background:rgba(36,62,51,0.9);border:1px solid rgba(126,242,178,0.35);color:#9ef5c5;margin-bottom:10px;
}

.game-type-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:12px}
.game-type-card{
 background:linear-gradient(155deg,rgba(27,41,35,0.9),rgba(15,24,20,0.95));
 border:1.5px solid rgba(91,126,109,0.45);border-radius:14px;
 padding:12px 8px;cursor:pointer;text-align:center;transition:all .18s ease;
}
.game-type-card:hover{transform:translateY(-2px);border-color:#a3c7b5;background:rgba(34,52,44,0.95)}
.game-type-card.selected{
 background:linear-gradient(155deg,rgba(68,50,14,0.92),rgba(28,21,7,0.96));
 border:2px solid #ffd97d;box-shadow:0 6px 22px rgba(230,190,99,0.32), inset 0 1px 0 rgba(255,255,255,0.2);
 transform:translateY(-2px);
}
.game-type-icon{font-size:28px;display:block;margin-bottom:4px;filter:drop-shadow(0 3px 6px rgba(0,0,0,0.5))}
.game-type-name{font-size:13.5px;font-weight:900;color:#fff}
.game-type-sub{font-size:10px;color:var(--muted);margin-top:2px;line-height:1.3}

.gold-shop-btn{
 width:100%;
 background:linear-gradient(135deg,#dfb03d 0%,#b8841c 50%,#8c610d 100%);
 border:2px solid #ffe699;color:#fff;font-size:16px;font-weight:950;
 padding:13px 16px;border-radius:14px;
 box-shadow:0 8px 24px rgba(230,190,99,0.36), inset 0 1px 0 rgba(255,255,255,0.4);
 text-shadow:0 1px 3px rgba(0,0,0,0.55);
}
.gold-shop-btn:hover{filter:brightness(1.08);transform:translateY(-1px)}

.admin-panel-btn{
 width:100%;
 background:linear-gradient(135deg,#b91c1c,#691111);
 border:2px solid #fca5a5;color:#fff;font-size:15px;font-weight:900;
 padding:11px 16px;border-radius:14px;margin-bottom:10px;
 box-shadow:0 6px 22px rgba(220,38,38,0.34);
}
.admin-panel-btn:hover{filter:brightness(1.1)}

.pro-auto-toggle-btn{
 background:linear-gradient(135deg,#9333ea,#581c87)!important;
 border:1.5px solid #f0abfc!important;color:#fff!important;
 font-weight:900!important;
 box-shadow:0 4px 16px rgba(192,38,211,0.35);
}
.pro-auto-toggle-btn.active-pro{
 background:linear-gradient(135deg,#16a34a,#14532d)!important;
 border:1.5px solid #86efac!important;
 box-shadow:0 0 20px rgba(74,222,128,0.55);
}

.live-ticker-box{
 background:linear-gradient(145deg,rgba(14,24,20,0.92),rgba(10,17,14,0.95));
 border:1px solid rgba(92,130,112,0.42);border-radius:14px;
 padding:11px 14px;margin-bottom:14px;text-align:left;
}
.live-ticker-row{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:12px}
.ticker-badge{
 background:rgba(25,58,44,0.9);border:1px solid rgba(76,209,146,0.55);color:#95f7c4;
 padding:3px 10px;border-radius:999px;font-size:11px;font-weight:800;
}

.auth-tabs{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:16px;background:rgba(10,16,14,0.9);padding:5px;border-radius:13px;border:1px solid rgba(82,115,99,0.4)}
.auth-tab{background:transparent;border:none;color:var(--muted);min-height:38px;border-radius:9px;font-size:14px;font-weight:800}
.auth-tab.active{background:linear-gradient(135deg,#b5892d,#7d5b18);color:#fff;box-shadow:0 4px 12px rgba(0,0,0,0.45)}
.auth-field{text-align:left;margin-bottom:12px}
.auth-field label{display:block;font-size:12px;color:#cde0d6;margin-bottom:5px;font-weight:700}
.auth-input{
 width:100%;background:#0a110e;border:1.5px solid #496155;border-radius:11px;
 color:#fff;padding:11px 13px;font-size:14px;outline:none;transition:border-color .15s,box-shadow .15s;
}
.auth-input:focus{border-color:var(--gold);box-shadow:0 0 0 3px rgba(230,190,99,0.16)}
.auth-msg{min-height:20px;font-size:13px;font-weight:700;margin-top:10px}
.auth-msg.err{color:#ff8585}
.auth-msg.ok{color:#7ef2b2}

.hidden{display:none!important}
.scoreboard{display:grid;grid-template-columns:1fr auto 1fr;gap:10px;margin:6px 0 12px}
.score{
 background:linear-gradient(155deg,rgba(36,52,46,0.92),rgba(20,30,27,0.96));
 border:1.5px solid rgba(112,140,125,0.45);border-radius:14px;padding:10px 12px;text-align:center;
 transition:all .2s ease;box-shadow:0 6px 18px rgba(0,0,0,0.35);
}
.score.active-turn{
 border-color:#ffd97d;
 box-shadow:0 0 20px rgba(230,190,99,0.32), inset 0 1px 0 rgba(255,255,255,0.15);
}
.score strong{display:block;font-size:clamp(24px,4vw,34px);color:#ffe08c;font-weight:950}
.score small{color:var(--muted);font-weight:700}
.turn{
 align-self:center;text-align:center;color:#ffe6a3;font-weight:800;font-size:14px;
 background:linear-gradient(145deg,rgba(26,40,34,0.95),rgba(16,25,21,0.98));
 padding:9px 16px;border-radius:12px;border:1.5px solid rgba(230,190,99,0.45);
 box-shadow:0 6px 18px rgba(0,0,0,0.4);
}

.stage{
 background:linear-gradient(165deg,rgba(23,33,29,0.95),rgba(13,20,17,0.98));
 border:1.5px solid rgba(105,134,119,0.45);border-radius:20px;padding:10px;
 box-shadow:0 22px 56px rgba(0,0,0,0.75), inset 0 1px 0 rgba(255,255,255,0.08);
 position:relative;transition:all .25s ease;
}
canvas#table{
 display:block;width:100%;height:auto;aspect-ratio:1.72/1;border-radius:13px;
 touch-action:none;user-select:none;-webkit-user-select:none;
 box-shadow:inset 0 0 24px rgba(0,0,0,0.65);
}

.top-table-actions{
 position:absolute;top:16px;right:16px;z-index:20;
 display:flex;gap:8px;align-items:center;flex-wrap:wrap;
}
.cam-pill-btn, .fs-btn, .in-screen-chat-btn{
 background:rgba(15,24,20,0.9);backdrop-filter:blur(8px);
 border:1.5px solid rgba(230,190,99,0.85);color:#ffe49e;
 border-radius:11px;padding:7px 13px;font-size:12px;font-weight:850;
 min-height:34px;cursor:pointer;box-shadow:0 6px 18px rgba(0,0,0,0.65);
 display:flex;align-items:center;gap:6px;
}
.in-screen-chat-btn{
 background:linear-gradient(135deg,#247a50,#164e33);
 border-color:#86efac;color:#fff;
}
.cam-pill-btn.cue-active{
 background:linear-gradient(135deg,#2d7550,#1b4d34);
 border-color:#72ebb0;color:#fff;
}
.cam-pill-btn:hover, .fs-btn:hover, .in-screen-chat-btn:hover{filter:brightness(1.12);transform:translateY(-1px)}

.aim-power-topleft{
 position:absolute;top:16px;left:16px;z-index:22;
 background:linear-gradient(145deg,rgba(18,29,24,0.95),rgba(10,17,14,0.96));
 backdrop-filter:blur(8px);
 border:2px solid #ffd56b;border-radius:13px;padding:8px 14px;
 color:#fff;font-weight:900;font-size:13px;
 box-shadow:0 8px 24px rgba(0,0,0,0.8), 0 0 16px rgba(255,213,107,0.25);
 pointer-events:none;
}
.aim-power-topleft b{color:#ffd56b;font-size:17px;margin-left:4px}

.fs-score-left, .fs-score-right, .fs-turn-topleft, .fs-chalk-left{
 display:none;position:fixed;z-index:25;
 background:rgba(16,24,21,0.9);backdrop-filter:blur(8px);
 border:1.5px solid #53665b;border-radius:11px;padding:6px 13px;
 font-size:12px;font-weight:700;color:#f4f3eb;pointer-events:none;
 align-items:center;gap:6px;box-shadow:0 4px 16px #0009;
}
.fs-turn-topleft{top:10px;left:12px;border-color:rgba(226,189,104,0.75);color:#f3dfa9;white-space:nowrap}
.fs-chalk-left{
 top:50%;left:10px;transform:translateY(-50%);
 pointer-events:auto;flex-direction:column;padding:8px 10px;gap:5px;
 background:linear-gradient(145deg,#1e88e5,#0d47a1)!important;
 border:1.5px solid #90caf9!important;color:#fff!important;
 cursor:pointer;box-shadow:0 6px 18px rgba(13,71,161,0.65);
}
.fs-chalk-left:active{transform:translateY(-50%) scale(.96)}
.fs-chalk-pct{font-size:11px;font-weight:900;color:#e3f2fd}

.fs-score-left{bottom:10px;left:12px;border-color:rgba(226,189,104,0.65)}
.fs-score-right{bottom:10px;right:12px;border-color:rgba(226,189,104,0.65)}
.fs-score-left b, .fs-score-right b{color:var(--gold);font-size:16px;font-weight:900}
.fs-active{border-color:var(--gold)!important;box-shadow:0 0 14px rgba(226,189,104,0.35)}

.stage.is-fullscreen{
 position:fixed!important;inset:0!important;z-index:9999!important;
 width:100vw!important;height:100vh!important;margin:0!important;
 padding:42px 84px 42px 84px!important;
 border-radius:0!important;border:none!important;background:#090e0c!important;
 display:flex!important;align-items:center!important;justify-content:center!important;
}
.stage.is-fullscreen canvas#table{
 width:auto!important;height:auto!important;
 max-width:100%!important;max-height:100%!important;
 aspect-ratio:1.72/1!important;
 box-shadow:0 0 48px #000d;
}
.stage.is-fullscreen .fs-score-left,
.stage.is-fullscreen .fs-score-right,
.stage.is-fullscreen .fs-turn-topleft,
.stage.is-fullscreen .fs-chalk-left{display:flex}
.stage.is-fullscreen .aim-power-topleft{top:48px;left:92px}

.in-stage-chat-box{
 position:absolute;
 right:12px;
 bottom:12px;
 z-index:45;
 width:min(290px, calc(100% - 24px));
 max-height:min(250px, calc(100% - 92px));
 background:linear-gradient(165deg,rgba(18,29,25,0.96),rgba(11,18,15,0.98));
 backdrop-filter:blur(10px);
 border:1.5px solid rgba(230,190,99,0.85);
 border-radius:16px;
 display:flex;
 flex-direction:column;
 overflow:hidden;
 box-shadow:0 16px 38px rgba(0, 0, 0, 0.88), 0 0 18px rgba(230,190,99,0.16);
}
.in-stage-chat-box .chat-header{padding:7px 11px}
.in-stage-chat-box .chat-header-title{font-size:12px}
.in-stage-chat-box .chat-messages{padding:8px;gap:6px;font-size:12px}
.in-stage-chat-box .chat-bubble{padding:6px 10px;font-size:12px;border-radius:11px}
.in-stage-chat-box .chat-img{max-width:148px;max-height:112px}
.in-stage-chat-box .chat-quick-bar{padding:4px 8px;gap:4px}
.in-stage-chat-box .chat-quick-chip{padding:2px 7px;font-size:10px;min-height:22px}
.in-stage-chat-box .chat-input-area{padding:6px 8px;gap:5px}
.in-stage-chat-box .chat-img-btn{min-height:30px;padding:0 7px;font-size:14px;border-radius:8px}
.in-stage-chat-box .chat-text-input{min-height:30px;padding:5px 8px;font-size:12px;border-radius:8px}
.in-stage-chat-box .chat-send-btn{min-height:30px;padding:0 10px;font-size:12px;border-radius:8px}
.in-stage-chat-box .chat-close-btn{min-height:24px;padding:2px 8px;font-size:11px}

.center-chat-popup{
 position:fixed;
 left:50%;
 top:50%;
 transform:translate(-50%, -50%);
 z-index:26000;
 width:min(365px, calc(100vw - 28px));
 background:linear-gradient(160deg, rgba(24, 38, 32, 0.98), rgba(11, 18, 15, 0.99));
 backdrop-filter:blur(12px);
 border:2px solid #ffd97d;
 border-radius:20px;
 padding:16px;
 color:#f5f4ed;
 box-shadow:0 24px 64px rgba(0, 0, 0, 0.94), 0 0 28px rgba(230, 190, 99, 0.36);
 animation:popCenterIn .2s cubic-bezier(.2,.9,.3,1.2);
}
@keyframes popCenterIn{
 from{opacity:0;transform:translate(-50%, -44%) scale(0.95)}
 to{opacity:1;transform:translate(-50%, -50%) scale(1)}
}
.center-popup-sender{
 font-size:13px;font-weight:900;color:#ffe08c;
 margin-bottom:7px;display:flex;align-items:center;justify-content:space-between;
}
.center-popup-msg{
 background:rgba(0,0,0,0.4);border:1px solid rgba(255,255,255,0.12);
 border-radius:12px;padding:10px 12px;font-size:14px;line-height:1.45;
 margin-bottom:10px;word-break:break-word;
}
.center-popup-img{
 max-width:100%;max-height:145px;border-radius:10px;display:block;margin-top:6px;
}
.center-popup-reply-row{
 display:flex;gap:6px;align-items:center;
}
.center-popup-input{
 flex:1;background:#0a110e;border:1.5px solid #597567;border-radius:10px;
 color:#fff;padding:8px 10px;font-size:13px;min-height:36px;outline:none;
}
.center-popup-input:focus{border-color:var(--gold)}

.compact-dock{
 display:flex;justify-content:space-between;align-items:center;gap:10px;
 flex-wrap:wrap;margin-top:10px;
 background:linear-gradient(145deg,rgba(23,34,29,0.94),rgba(15,23,20,0.96));
 border:1px solid rgba(88,122,106,0.42);border-radius:14px;padding:10px 14px;
 box-shadow:0 6px 20px rgba(0,0,0,0.35);
}
.compact-left{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.compact-right{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-left:auto}
.blue-chalk-btn{
 background:linear-gradient(135deg,#1e88e5,#0d47a1)!important;
 border:1.5px solid #90caf9!important;color:#fff!important;
 font-weight:850;padding:10px 15px;border-radius:11px;cursor:pointer;
 box-shadow:0 4px 16px rgba(30,136,229,0.4), inset 0 1px 0 rgba(255,255,255,0.25);
}
.blue-chalk-btn:hover{filter:brightness(1.1)}
.pull-power-pad{
 display:flex;align-items:center;gap:8px;background:#0b120f;
 border:1.5px solid rgba(230,190,99,0.8);border-radius:11px;padding:7px 12px;
 user-select:none;touch-action:none;cursor:ns-resize;
}
.pull-power-pad.pulling{background:#28210f;box-shadow:0 0 16px rgba(230,190,99,0.42)}

.controls{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:8px;margin-top:10px}
button,select{
 background:linear-gradient(145deg,#2c3c35,#1e2a25);color:#fff;
 border:1px solid rgba(118,148,133,0.5);border-radius:11px;
 padding:11px 10px;font-size:13px;font-weight:750;min-height:44px;
 cursor:pointer;transition:transform .12s ease,background .15s ease,box-shadow .15s ease;
 box-shadow:0 3px 10px rgba(0,0,0,0.28);
}
button:hover{background:linear-gradient(145deg,#374b42,#25342e);border-color:#9fc2b1}
button:active{transform:scale(.97)}
button.primary{
 background:linear-gradient(135deg,#b5892d,#7c5a17);
 border-color:#ffd97d;color:#fff;
 box-shadow:0 4px 14px rgba(181,137,45,0.28);
}
button.primary:hover{filter:brightness(1.08)}
button.ai-btn{
 background:linear-gradient(135deg,#257a50,#164f33);
 border-color:#6ee7ad;color:#fff;
 box-shadow:0 4px 14px rgba(37,122,80,0.3);
}
button.ai-btn:hover{filter:brightness(1.08)}
button.stop-cashout-btn{
 background:linear-gradient(135deg,#e07a0c,#994206);
 border-color:#fde047;color:#fff;font-weight:900;
 box-shadow:0 4px 16px rgba(224,122,12,0.32);
}
button.stop-cashout-btn:hover{filter:brightness(1.08)}
button.danger{
 background:linear-gradient(135deg,#6e2626,#471515);
 border-color:#c25555;color:#fff;
}
button.danger:hover{filter:brightness(1.08)}

.panel{
 margin-top:10px;
 background:linear-gradient(155deg,rgba(26,38,33,0.94),rgba(15,23,20,0.97));
 border:1px solid rgba(88,122,106,0.42);border-radius:14px;padding:13px 15px;
 box-shadow:0 8px 24px rgba(0,0,0,0.35);
}
.row{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.row label{font-size:13px;color:var(--muted)}
input[type=range]{width:min(190px,42vw);accent-color:var(--gold)}

.chalk-meter-wrap{display:flex;align-items:center;gap:8px;background:#0c1411;padding:6px 11px;border-radius:10px;border:1px solid rgba(66,102,86,0.5)}
.chalk-bar-bg{width:82px;height:9px;background:#070c0a;border-radius:99px;overflow:hidden;border:1px solid #3c5449}
.chalk-bar-fill{height:100%;width:100%;background:linear-gradient(90deg,#2c82c9,#68c9ff);transition:width .2s}

#message, #boardMessage{color:#ffe294;min-height:24px;font-weight:800;font-size:15px}
.rule-hint{color:#a4c9b7;font-size:12px;margin-top:6px;line-height:1.45}
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:10px}
.stat{background:rgba(11,18,15,0.85);border:1px solid rgba(64,95,81,0.35);border-radius:10px;padding:9px;text-align:center;font-size:12px;color:var(--muted)}
.stat b{display:block;color:#fff;font-size:18px;margin-top:2px}
.room-pill{
 background:rgba(16,26,22,0.95);border:1.5px solid var(--gold);color:#ffe49e;
 padding:5px 12px;border-radius:10px;font-family:monospace;font-weight:900;font-size:14px;
 box-shadow:0 0 12px rgba(230,190,99,0.2);
}

.board-lounge-wrap{max-width:740px;margin:0 auto;position:relative}
.board-frame{
 background:linear-gradient(145deg,#66391b,#2e1608);
 border:3px solid #e0b05b;border-radius:22px;padding:16px;
 box-shadow:0 26px 64px rgba(0,0,0,0.9), inset 0 2px 12px rgba(255,228,165,0.35);
 position:relative;
}
.board-top-bar{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px;flex-wrap:wrap}
.board-top-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.board-game-badge{
 background:rgba(15,24,20,0.9);border:1.5px solid var(--gold);color:#ffe49e;
 padding:6px 13px;border-radius:10px;font-size:12px;font-weight:850;
}
.board-lounge-wrap.is-fullscreen{
 position:fixed!important;inset:0!important;z-index:9999!important;
 max-width:100vw!important;width:100vw!important;height:100vh!important;
 background:#090e0c!important;padding:12px 16px!important;
 display:flex!important;flex-direction:column!important;justify-content:center!important;align-items:center!important;
}
.board-lounge-wrap.is-fullscreen .board-frame{width:min(78vh, 88vw)!important;padding:10px!important}
.board-lounge-wrap.is-fullscreen .scoreboard{width:min(78vh, 88vw)!important;margin-bottom:6px!important}
.board-lounge-wrap.is-fullscreen .controls,
.board-lounge-wrap.is-fullscreen .captured-tray,
.board-lounge-wrap.is-fullscreen .panel{display:none!important}
.board-inner-bevel{background:#180b04;padding:8px;border-radius:13px;border:2px solid #94612e;box-shadow:inset 0 5px 16px #000d}
.board-grid{display:grid;grid-template-columns:repeat(8,1fr);aspect-ratio:1/1;width:100%;border-radius:7px;overflow:hidden;user-select:none;touch-action:manipulation}
.sq{position:relative;display:flex;align-items:center;justify-content:center;cursor:pointer;transition:filter .12s}
.sq.light{background:linear-gradient(135deg,#f6e4c8,#e4c496);box-shadow:inset 0 0 10px rgba(130,85,40,0.22)}
.sq.dark{background:linear-gradient(135deg,#8c562e,#61381b);box-shadow:inset 0 0 12px rgba(0,0,0,0.44)}
.sq.selected{box-shadow:inset 0 0 0 4px #ffd54f, 0 0 18px rgba(255,213,79,0.78)!important;z-index:2}
.sq.last-from{background:linear-gradient(135deg,rgba(255,224,102,0.58),rgba(218,175,55,0.45))!important}
.sq.last-to{background:linear-gradient(135deg,rgba(110,231,160,0.55),rgba(55,175,110,0.44))!important}
.sq.valid-move::after{
 content:"";width:28%;height:28%;border-radius:50%;
 background:radial-gradient(circle,#7ef2b2,#259b5c);
 box-shadow:0 2px 8px rgba(0,0,0,0.6);pointer-events:none;
}
.sq.valid-capture::after{
 content:"";position:absolute;inset:8%;border-radius:50%;
 border:4px solid #ff6b6b;box-shadow:0 0 12px rgba(255,80,80,0.75);pointer-events:none;
}
.sq-coord-rank{position:absolute;top:2px;left:4px;font-size:10px;font-weight:900;opacity:0.65;pointer-events:none}
.sq-coord-file{position:absolute;bottom:1px;right:4px;font-size:10px;font-weight:900;opacity:0.65;pointer-events:none}
.sq.light .sq-coord-rank, .sq.light .sq-coord-file{color:#5c3818}
.sq.dark .sq-coord-rank, .sq.dark .sq-coord-file{color:#f0d9b5}

.chess-piece{width:86%;height:86%;display:flex;align-items:center;justify-content:center;transition:transform .16s cubic-bezier(.2,.9,.3,1.2);pointer-events:none;position:relative}
.sq:hover .chess-piece{transform:translateY(-3px) scale(1.05)}
.chess-piece svg{width:100%;height:100%;filter:drop-shadow(0 6px 6px rgba(0,0,0,0.72))}

.checker-disc{width:80%;height:80%;border-radius:50%;position:relative;display:flex;align-items:center;justify-content:center;transition:transform .16s cubic-bezier(.2,.9,.3,1.2);pointer-events:none}
.sq:hover .checker-disc{transform:translateY(-3px) scale(1.06)}
.checker-disc.white{
 background:radial-gradient(circle at 32% 28%, #ffffff 0%, #f5ede0 45%, #cbbba0 85%, #968367 100%);
 border:2px solid #fff8e8;
 box-shadow:0 7px 0 #857256, 0 11px 15px rgba(0,0,0,0.7), inset 0 0 0 5px rgba(180,155,120,0.35);
}
.checker-disc.black{
 background:radial-gradient(circle at 32% 28%, #585e68 0%, #272a30 48%, #121417 88%, #07080a 100%);
 border:2px solid #737b87;
 box-shadow:0 7px 0 #090a0c, 0 11px 15px rgba(0,0,0,0.78), inset 0 0 0 5px rgba(255,255,255,0.14);
}
.checker-disc::before{content:"";position:absolute;inset:18%;border-radius:50%;border:2px solid rgba(255,255,255,0.24)}
.checker-king-crown{font-size:clamp(16px,3.2vw,24px);z-index:2;filter:drop-shadow(0 2px 3px rgba(0,0,0,0.75))}

.captured-tray{
 display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;
 background:rgba(16,25,21,0.92);border:1px solid rgba(82,115,99,0.42);border-radius:12px;
 padding:8px 13px;margin-top:8px;font-size:12px;color:var(--muted);
}

.modal-backdrop{
 position:fixed;inset:0;z-index:25000;
 background:rgba(0,0,0,0.84);backdrop-filter:blur(8px);
 display:flex;align-items:center;justify-content:center;padding:14px;overflow-y:auto;
}
.modal-card{
 width:min(780px, 100%);max-height:88vh;overflow-y:auto;
 background:linear-gradient(170deg,rgba(28,41,35,0.98),rgba(13,20,17,0.99));
 border:2px solid rgba(230,190,99,0.85);border-radius:22px;padding:20px;
 box-shadow:0 26px 70px #000;
}
.modal-top{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px;border-bottom:1px solid rgba(90,126,108,0.38);padding-bottom:10px}
.modal-title{font-size:20px;font-weight:950;color:#ffe294}
.gold-cat-title{font-size:13px;font-weight:850;color:#ffe49e;text-align:left;margin:12px 0 8px}
.gold-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(165px,1fr));gap:10px}
.gold-item{
 background:linear-gradient(155deg,rgba(36,48,42,0.94),rgba(18,26,22,0.98));
 border:1px solid rgba(102,132,116,0.48);border-radius:15px;padding:12px;
 display:flex;flex-direction:column;justify-content:space-between;gap:8px;text-align:center;
 box-shadow:0 6px 18px rgba(0,0,0,0.35);
}
.gold-bar-preview{
 height:56px;border-radius:11px;
 background:linear-gradient(135deg,#fae392 0%,#dfb03c 38%,#fff3c4 52%,#b5821c 85%,#f5d06a 100%);
 border:1.5px solid #fff5cc;box-shadow:inset 0 2px 6px rgba(255,255,255,0.65),0 5px 14px rgba(0,0,0,0.55);
 display:flex;flex-direction:column;align-items:center;justify-content:center;
 color:#3a2300;font-weight:950;line-height:1.15;
}
.gold-bar-preview small{font-size:9px;letter-spacing:1px}
.gold-bar-preview span{font-size:13px}
.gold-weight-txt{font-size:14px;font-weight:900;color:#fff}
.gold-meta-txt{font-size:11px;color:var(--muted)}
.gold-price-txt{font-size:13px;font-weight:850;color:#ffe08c}
.gold-sell-est{font-size:11px;color:#8cf5be;font-weight:750}
.gold-buy-btn{min-height:36px;padding:7px 10px;font-size:12px;background:linear-gradient(135deg,#c49227,#825d11);border-color:#ffd97d}

.vault-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:12px}
.vault-card{
 background:rgba(16,25,21,0.95);border:1.5px solid rgba(110,140,124,0.5);border-radius:15px;padding:12px;
 display:flex;flex-direction:column;gap:8px;
}
.vault-actions{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.vault-dl-btn{background:linear-gradient(135deg,#257a50,#164f33);border:1px solid #6ee7ad;color:#fff;min-height:36px;padding:7px 8px;font-size:12px;border-radius:10px}
.vault-sell-btn{background:linear-gradient(135deg,#b5892d,#7c5a17);border:1px solid #ffd97d;color:#fff;min-height:36px;padding:7px 8px;font-size:12px;border-radius:10px}

.admin-box{background:rgba(14,22,19,0.92);border:1px solid rgba(78,108,94,0.45);border-radius:15px;padding:14px;margin-bottom:14px;text-align:left}
.admin-box h4{margin:0 0 10px 0;color:#fca5a5;font-size:15px}
.admin-inline-form{display:grid;grid-template-columns:1fr 1fr auto;gap:8px;align-items:end}
.admin-user-table{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}
.admin-user-table th,.admin-user-table td{padding:7px 8px;border-bottom:1px solid #26362f;text-align:left}
.admin-user-table th{color:var(--gold)}

.vault-bottom-bar{
 position:fixed;left:16px;bottom:18px;z-index:19999;
 background:linear-gradient(135deg,#4d360b,#291c05);
 border:2px solid #ffd97d;color:#ffeba8;
 border-radius:999px;padding:10px 17px;font-size:13px;font-weight:950;
 display:flex;align-items:center;gap:8px;
 box-shadow:0 12px 30px rgba(0,0,0,0.85), 0 0 16px rgba(230,190,99,0.25);cursor:pointer;
}
.vault-bottom-bar:hover{transform:translateY(-2px);filter:brightness(1.1)}

.chat-badge{
 background:#ef4444;color:#fff;font-size:11px;font-weight:900;
 min-width:20px;height:20px;border-radius:999px;padding:0 5px;
 display:inline-flex;align-items:center;justify-content:center;
 border:1.5px solid #fff;box-shadow:0 2px 8px #0008;
 animation:pulseBadge 1.4s infinite;
}
@keyframes pulseBadge{0%,100%{transform:scale(1)}50%{transform:scale(1.18)}}

.chat-header{
 background:linear-gradient(135deg,#243830,#14201b);
 padding:10px 13px;border-bottom:1px solid rgba(90,126,108,0.42);
 display:flex;justify-content:space-between;align-items:center;
}
.chat-header-title{font-weight:850;font-size:13px;color:#ffe294;display:flex;align-items:center;gap:7px}
.chat-online-dot{width:9px;height:9px;border-radius:50%;background:#4ade80;box-shadow:0 0 8px #4ade80}
.chat-close-btn{background:#2d3e37;border:1px solid #597367;color:#fff;min-height:28px;padding:3px 9px;border-radius:8px;font-size:11px}

.chat-messages{
 flex:1;overflow-y:auto;padding:10px;display:flex;flex-direction:column;gap:8px;
 background:radial-gradient(circle at top,#1a2924,#0e1613);
}
.chat-empty{margin:auto;text-align:center;color:#93a89e;font-size:12px;padding:12px}
.chat-msg{display:flex;flex-direction:column;max-width:85%}
.chat-msg.me{align-self:flex-end;align-items:flex-end}
.chat-msg.other{align-self:flex-start;align-items:flex-start}
.chat-sender{font-size:10px;color:#a3b8ae;margin-bottom:2px;padding:0 4px}
.chat-bubble{padding:7px 11px;border-radius:13px;font-size:13px;line-height:1.35;word-break:break-word;position:relative}
.chat-msg.me .chat-bubble{background:linear-gradient(135deg,#267850,#185236);border:1px solid rgba(110,231,173,0.45);color:#fff;border-bottom-right-radius:4px}
.chat-msg.other .chat-bubble{background:#24322c;border:1px solid #495e55;color:#f5f4ed;border-bottom-left-radius:4px}
.chat-img{max-width:190px;max-height:160px;border-radius:9px;display:block;margin-top:4px;cursor:zoom-in;border:1px solid rgba(255,255,255,0.22)}
.chat-time{font-size:9px;opacity:0.68;margin-top:2px;text-align:right}

.chat-quick-bar{display:flex;gap:5px;padding:5px 8px;background:#111916;border-top:1px solid #283831;overflow-x:auto}
.chat-quick-chip{background:#21302a;border:1px solid #435950;color:#e0ede7;border-radius:999px;padding:3px 8px;font-size:10px;min-height:24px;white-space:nowrap}
.chat-quick-chip:hover{background:#2e423a;border-color:var(--gold)}

.chat-input-area{padding:7px 8px;background:#182420;border-top:1px solid #32463d;display:flex;gap:5px;align-items:center}
.chat-img-btn{background:#253630;border:1px solid #526b60;color:#9cd8ff;min-height:34px;padding:0 9px;border-radius:9px;font-size:15px;display:flex;align-items:center;justify-content:center;flex-shrink:0}
.chat-text-input{flex:1;background:#0c1311;border:1px solid #495e55;border-radius:9px;color:#fff;padding:6px 10px;font-size:13px;min-height:34px;outline:none}
.chat-text-input:focus{border-color:var(--gold)}
.chat-send-btn{background:linear-gradient(135deg,#b5892d,#7c5a17);border:1px solid #ffd97d;color:#fff;min-height:34px;padding:0 12px;border-radius:9px;font-size:12px;flex-shrink:0}

.img-lightbox{position:fixed;inset:0;z-index:30000;background:rgba(0,0,0,0.92);display:flex;align-items:center;justify-content:center;padding:20px;cursor:zoom-out}
.img-lightbox img{max-width:95vw;max-height:92vh;border-radius:12px;border:2px solid var(--gold)}

@media(max-width:780px){
 .controls{grid-template-columns:repeat(2,minmax(0,1fr))}
 .compact-right{width:100%;margin-left:0;justify-content:space-between}
 .admin-inline-form{grid-template-columns:1fr}
}
@media(max-width:650px){
 .stage{padding:5px;border-radius:16px}
 .board-frame{padding:8px;border-radius:16px}
 button,select{font-size:13px;padding:9px 8px}
 .top-table-actions{top:8px;right:8px;gap:5px}
 .cam-pill-btn, .fs-btn, .in-screen-chat-btn{padding:5px 9px;font-size:11px;min-height:30px}
 .aim-power-topleft{top:8px;left:8px;padding:5px 10px;font-size:11px}
 .aim-power-topleft b{font-size:14px}
 .stage.is-fullscreen{padding:38px 68px 38px 68px!important}
 .stage.is-fullscreen .aim-power-topleft{top:42px;left:74px}
 .fs-chalk-left{left:6px;padding:7px 7px;font-size:10px}
 .fs-turn-topleft{top:8px;left:10px;padding:5px 10px;font-size:11px}
 .fs-score-left, .fs-score-right{bottom:8px;padding:5px 10px;font-size:11px}
 .fs-score-left{left:10px}
 .fs-score-right{right:10px}
 .fs-score-left b, .fs-score-right b{font-size:14px}
 .vault-bottom-bar{left:10px;bottom:12px;padding:8px 13px;font-size:12px}
 .in-stage-chat-box{
  right:8px;bottom:8px;
  width:min(225px, calc(100% - 16px));
  max-height:min(178px, calc(100% - 76px));
 }
}
</style>
</head>
<body>
<header>
 <div>
  <div class="brand">NEXORA</div>
  <div class="sub">SNOOKER • CHESS • CHECKERS • REAL-TIME ONLINE</div>
 </div>
 <div class="header-right">
  <div id="headerBalanceInfo" class="balance-pill hidden">
   💰 ยอดเงิน: <b id="topBalanceVal">0.00</b> บาท
  </div>
  <div id="headerRoomInfo" class="hidden">
   <span class="room-pill" id="topRoomCode">ห้อง: ---</span>
  </div>
  <div id="headerUserInfo" class="user-pill hidden">
   <span>🎱 <b id="topUserDisplay">ผู้เล่น</b></span>
   <span id="headerProBadge" class="pro-badge hidden">⚡ PRO</span>
   <span id="headerAdminBadge" class="admin-badge hidden">🛡️ ADMIN</span>
   <button id="btnLogout" class="logout-mini-btn" title="ออกจากระบบ">ออกจากระบบ</button>
  </div>
 </div>
</header>

<main>
 <div id="authScreen" class="lobby-box">
  <div class="lobby-title">ยินดีต้อนรับสู่ NEXORA Lounge</div>
  <div class="lobby-desc">เข้าสู่ระบบหรือสมัครสมาชิกเพื่อสร้างห้องเล่นสนุกเกอร์ หมากรุก หมากฮอส แลกคะแนนเป็นเงิน และซื้อทอง</div>

  <div class="auth-tabs">
   <button type="button" class="auth-tab active" id="tabLogin">เข้าสู่ระบบ</button>
   <button type="button" class="auth-tab" id="tabRegister">สมัครสมาชิก</button>
  </div>

  <form id="loginForm" class="lobby-section" style="margin-bottom:0">
   <div class="auth-field">
    <label for="loginUsername">ชื่อผู้ใช้ (Username)</label>
    <input id="loginUsername" class="auth-input" maxlength="24" placeholder="กรอกชื่อผู้ใช้" autocomplete="username" required>
   </div>
   <div class="auth-field">
    <label for="loginPassword">รหัสผ่าน (Password)</label>
    <input id="loginPassword" type="password" class="auth-input" maxlength="64" placeholder="กรอกรหัสผ่าน" autocomplete="current-password" required>
   </div>
   <button type="submit" class="primary" style="width:100%;font-size:15px;margin-top:4px">เข้าสู่ระบบ</button>
  </form>

  <form id="registerForm" class="lobby-section hidden" style="margin-bottom:0">
   <div class="auth-field">
    <label for="regDisplayName">ชื่อที่แสดงในเกม (Display Name)</label>
    <input id="regDisplayName" class="auth-input" maxlength="24" placeholder="เช่น เซียนสนุ๊ก01" required>
   </div>
   <div class="auth-field">
    <label for="regUsername">ชื่อผู้ใช้สำหรับล็อกอิน (Username)</label>
    <input id="regUsername" class="auth-input" maxlength="24" placeholder="ภาษาอังกฤษหรือตัวเลข 3-20 ตัว" autocomplete="username" required>
   </div>
   <div class="auth-field">
    <label for="regPassword">รหัสผ่าน (อย่างน้อย 4 ตัวอักษร)</label>
    <input id="regPassword" type="password" class="auth-input" maxlength="64" placeholder="ตั้งรหัสผ่าน" autocomplete="new-password" required>
   </div>
   <div class="auth-field">
    <label for="regPasswordConfirm">ยืนยันรหัสผ่าน</label>
    <input id="regPasswordConfirm" type="password" class="auth-input" maxlength="64" placeholder="กรอกรหัสผ่านอีกครั้ง" autocomplete="new-password" required>
   </div>
   <button type="submit" class="ai-btn" style="width:100%;font-size:15px;margin-top:4px">สมัครสมาชิกและเข้าเล่นทันที</button>
  </form>

  <div id="authMessage" class="auth-msg err"></div>
 </div>

 <div id="lobbyScreen" class="lobby-box hidden">
  <div class="lobby-title">เลือกเกม & เข้าสู่สนามออนไลน์</div>
  <div class="lobby-desc">สวัสดีคุณ <b id="lobbyWelcomeName" style="color:var(--gold)">ผู้เล่น</b> <span id="lobbyProStatusTxt"></span> • เรทคะแนน: <b>2 คะแนน = 10,000 บาท</b></div>

  <button id="btnOpenAdminPanel" class="admin-panel-btn hidden">🛡️ แผงควบคุม ADMIN (เสกเงิน / โอนเงิน / จัดการบัญชีโปร)</button>

  <div class="live-ticker-box">
   <div class="live-ticker-row">
    <span class="ticker-badge">📅 ราคาทองเปลี่ยนทุกๆ 1 วัน (สตาร์ท 50,000 • สูงสุดไม่เกิน 1,000,000 บาท/บาท)</span>
   </div>
   <div class="live-ticker-row" style="margin-top:6px">
    <span>ราคาซื้อทอง (1 บาท): <b id="lobbyGoldBuy" style="color:#ffd97d">50,000.00</b> บาท</span>
    <span>ราคารับขายคืน (1 บาท): <b id="lobbyGoldSell" style="color:#8cf5be">50,000.00</b> บาท</span>
   </div>
  </div>

  <div style="margin-bottom:14px">
   <button class="gold-shop-btn" id="btnOpenGoldShop">🪙 ซื้อทอง (0.03g - 1g และ 1 บาท - 10 บาท)</button>
  </div>
  
  <div class="lobby-section">
   <div style="font-weight:700;margin-bottom:8px;color:#e8efe9">1. สร้างห้องใหม่ (กติกามาตรฐานสากลทั้ง 3 เกม)</div>
   <div class="game-type-grid" id="gameTypeGrid">
    <div class="game-type-card selected" data-gtype="snooker">
     <span class="game-type-icon">🎱</span>
     <div class="game-type-name">สนุกเกอร์</div>
     <div class="game-type-sub">แดง1 เหลือง2 เขียว3 น้ำตาล4 น้ำเงิน5 ชมพู6 ดำ7</div>
    </div>
    <div class="game-type-card" data-gtype="chess">
     <span class="game-type-icon">♟️</span>
     <div class="game-type-name">หมากรุกสากล</div>
     <div class="game-type-sub">เดินมาตรฐาน • รุกฆาต/กินคิง</div>
    </div>
    <div class="game-type-card" data-gtype="checkers">
     <span class="game-type-icon">🔴</span>
     <div class="game-type-name">หมากฮอส</div>
     <div class="game-type-sub">บังคับกิน • กินต่อ • เข้าฮอส</div>
    </div>
   </div>

   <div class="row" id="snookerRuleRow" style="justify-content:center;margin-bottom:10px">
    <label>กติกาสนุ๊ก:</label>
    <select id="lobbyRule">
     <option value="15">15 ลูกแดง (มาตรฐานสากล)</option>
     <option value="6" selected>6 ลูกแดง (จบไว)</option>
     <option value="practice">ฝึกซ้อม</option>
    </select>
   </div>
   <button class="primary" id="btnCreateRoom" style="width:100%">+ สร้างห้องเกมใหม่</button>
  </div>

  <div class="lobby-section" style="margin-bottom:0">
   <div style="font-weight:700;margin-bottom:8px;color:#e8efe9">2. เข้าร่วมห้องเพื่อน (ใส่รหัส 3 ตัว)</div>
   <div style="display:flex;gap:8px;justify-content:center;align-items:center">
    <input id="inputRoomCode" class="code-input" maxlength="3" placeholder="รหัส" autocomplete="off">
    <button class="primary" id="btnJoinRoom">เข้าห้อง</button>
   </div>
   <div id="lobbyError" style="color:#ff7b7b;font-size:13px;margin-top:8px;min-height:18px"></div>
  </div>
 </div>

 <div id="waitScreen" class="lobby-box hidden">
  <div class="status-badge" id="waitStatus">กำลังรอผู้เล่นคนที่ 2...</div>
  <div class="lobby-title" id="waitGameTitle">รหัสห้องของคุณ</div>
  <div class="code-display" id="displayRoomCode">---</div>
  <div class="lobby-desc" id="waitDesc">ส่งรหัส 3 ตัวนี้ให้เพื่อนกรอกในหน้าแรก เพื่อเข้ามาดวลกันแบบเรียลไทม์และแชทคุยได้ทันที</div>
  
  <div class="lobby-section">
   <div style="font-size:13px;color:var(--muted);margin-bottom:8px">ไม่อยากรอเพื่อน? สามารถเริ่มแข่งกับ AI ได้ทันที</div>
   <div class="row" style="justify-content:center;margin-bottom:10px">
    <label>ระดับ AI:</label>
    <select id="waitAiDiff">
     <option value="easy">ง่าย</option>
     <option value="medium" selected>ปานกลาง</option>
     <option value="hard">ยาก (แม่นยำ)</option>
    </select>
   </div>
   <button class="ai-btn" id="btnPlayAI" style="width:100%;font-size:16px">🤖 เล่นกับ AI เลย (ไม่ต้องรอ)</button>
  </div>
  
  <div class="btn-group">
   <button class="primary hidden" id="btnStartFriend" style="width:100%;font-size:16px">▶ เริ่มเกมกับเพื่อนเลย!</button>
   <button class="danger" id="btnLeaveWait" style="width:100%">ออกจากห้อง</button>
  </div>
 </div>

 <div id="gameScreen" class="hidden">
  <div class="scoreboard">
   <div class="score" id="cardP1"><small id="p1name">ผู้เล่น 1 (คุณ)</small><strong id="score1">0</strong><small>คะแนน</small></div>
   <div class="turn" id="turn">ตาผู้เล่น 1</div>
   <div class="score" id="cardP2"><small id="p2name">ผู้เล่น 2</small><strong id="score2">0</strong><small>คะแนน</small></div>
  </div>

  <div class="stage" id="tableStage">
   <div class="aim-power-topleft hidden" id="aimPowerHud">
    🎯 แรงแทง: <b id="aimPowerHudVal">55%</b>
   </div>
   <div class="fs-turn-topleft" id="fsTurn">ตาของคุณ!</div>
   <button class="fs-chalk-left" id="fsBtnChalk" title="ฝนหัวไม้คิว">
    <span>🟦 ฝนหัว</span>
    <span class="fs-chalk-pct" id="fsChalkPct">100%</span>
   </button>
   <div class="fs-score-left" id="fsCardP1">
    <span id="fsP1Label">ผู้เล่น 1</span>: <b id="fsScore1">0</b>
   </div>
   <div class="fs-score-right" id="fsCardP2">
    <span id="fsP2Label">ผู้เล่น 2</span>: <b id="fsScore2">0</b>
   </div>

   <div class="top-table-actions">
    <button class="in-screen-chat-btn" id="btnChatInSnooker" title="เปิด/ย่อแชทในหน้าจอเกม">
     💬 แชท <span id="badgeChatSnooker" class="chat-badge hidden">0</span>
    </button>
    <button class="cam-pill-btn cue-active" id="btnToggleCam" title="สลับมุมมองโต๊ะ">🎱 มุมมอง: ขอบโต๊ะ 3D</button>
    <button class="fs-btn" id="btnFullscreen" title="ขยายโต๊ะเต็มหน้าจอ">⛶ ขยายเต็มจอ</button>
   </div>
   <canvas id="table" width="1200" height="700"></canvas>
  </div>

  <div class="compact-dock" id="compactDock">
   <div class="compact-left">
    <button class="blue-chalk-btn" id="btnChalk">🟦 ฝนหัวไม้คิว</button>
    <div class="chalk-meter-wrap" title="ความพร้อมของหัวคิวหลังฝนชอล์ก (ไม่ฝนหัวคิวจะไม่แม่น)">
     <span style="font-size:12px;color:#8fd3ff;font-weight:700">หัวคิว</span>
     <div class="chalk-bar-bg"><div class="chalk-bar-fill" id="chalkBar"></div></div>
     <span id="chalkPct" style="font-size:12px;font-weight:800;color:#bce6ff">100%</span>
    </div>
   </div>

   <div class="compact-right">
    <div class="pull-power-pad" id="pullPowerPad" title="ลากไปข้างหน้า (ขึ้นบน) เพื่อเพิ่มแรง / ลากถอยหลัง (ลงล่าง) เพื่อลดแรง">
     <span style="font-size:12px;color:#f3dfa9;font-weight:800">↕ ลากขึ้นเพิ่มแรง / ลงลดแรง:</span>
     <b id="pullPowerVal" style="color:#ffd56b;font-size:15px;min-width:42px;text-align:right">55%</b>
    </div>
    <label for="power" style="font-size:12px;color:var(--muted)">แรงแทง</label>
    <input id="power" type="range" min="10" max="100" value="55">
    <label style="font-size:12px;color:var(--muted)"><input id="guide" type="checkbox" checked> เส้นช่วยเล็ง</label>
   </div>
  </div>

  <div class="controls">
   <button id="btnProSnooker" class="pro-auto-toggle-btn hidden">⚡ โปรแทงลงอัตโนมัติ: ปิด</button>
   <button class="stop-cashout-btn" id="btnStopCashoutSnooker">⏹ หยุดเกม (รับตังค์เลย)</button>
   <button class="primary" id="rack">จัดลูกใหม่</button>
   <button id="replay">ดูรีเพลย์ล่าสุด</button>
   <button id="sound">เสียง: เปิด</button>
   <button class="danger" id="leaveGame">ออกจากห้อง (เสียแต้มฟรี)</button>
  </div>

  <div class="panel">
   <div id="message">ยิงเสร็จแล้วลากเลื่อนดูรอบโต๊ะ 360° ได้ทุกจุดบนหน้าจอ • ตอนยิงลูกจะพุ่งตรงตามเส้นช่วยเล็ง</div>
   <div class="rule-hint">แต้มมาตรฐานสากล: แดง 1 • เหลือง 2 • เขียว 3 • น้ำตาล 4 • น้ำเงิน 5 • ชมพู 6 • ดำ 7 • กด "หยุดเกม" เพื่อสรุปคะแนนและรับเงิน (2 แต้ม = 10,000 บาท) • หากกดออกจากห้อง/เว็บ คะแนนที่ยังไม่สรุปจะหายฟรี!</div>
   <div class="stats">
    <div class="stat">จำนวนครั้งที่แทง<b id="shots">0</b></div>
    <div class="stat">ลูกลงหลุม<b id="pots">0</b></div>
    <div class="stat">ฟาวล์<b id="fouls">0</b></div>
   </div>
  </div>
 </div>

 <div id="boardGameScreen" class="hidden">
  <div class="board-lounge-wrap" id="boardStageWrap">
   <div class="scoreboard">
    <div class="score" id="boardCardP1">
     <small id="boardP1Name">ผู้เล่น 1 (ฝ่ายขาว)</small>
     <strong id="boardScore1">0</strong>
     <small id="boardSub1">หมากที่กินได้</small>
    </div>
    <div class="turn" id="boardTurn">ตาฝ่ายขาว</div>
    <div class="score" id="boardCardP2">
     <small id="boardP2Name">ผู้เล่น 2 (ฝ่ายดำ)</small>
     <strong id="boardScore2">0</strong>
     <small id="boardSub2">หมากที่กินได้</small>
    </div>
   </div>

   <div class="board-frame">
    <div class="board-top-bar">
     <span class="board-game-badge" id="boardGameBadge">♟️ หมากรุกสากล</span>
     <div class="board-top-actions">
      <button class="in-screen-chat-btn" id="btnChatInBoard" title="เปิด/ย่อแชทในหน้าจอเกม">
       💬 แชท <span id="badgeChatBoard" class="chat-badge hidden">0</span>
      </button>
      <button class="fs-btn" id="btnBoardFullscreen" title="ขยายเต็มจอ">⛶ ขยายเต็มจอ</button>
     </div>
    </div>
    <div class="board-inner-bevel">
     <div id="boardGrid" class="board-grid"></div>
    </div>
   </div>

   <div class="captured-tray">
    <div>ฝ่ายขาวกิน: <span id="capByWhite" style="color:#fff;font-weight:700">-</span></div>
    <div>ฝ่ายดำกิน: <span id="capByBlack" style="color:#fff;font-weight:700">-</span></div>
   </div>

   <div class="controls">
    <button id="btnProBoard" class="pro-auto-toggle-btn hidden">⚡ โปรช่วยเดินชนะ: ปิด</button>
    <button class="stop-cashout-btn" id="btnStopCashoutBoard">⏹ หยุดเกม (รับตังค์เลย)</button>
    <button class="primary" id="btnBoardReset">เริ่มกระดานใหม่</button>
    <button id="btnBoardFlip">🔄 กลับด้านกระดาน</button>
    <button id="btnBoardSound">เสียง: เปิด</button>
    <button class="danger" id="btnBoardLeave">ออกจากห้อง (เสียแต้มฟรี)</button>
   </div>

   <div class="panel">
    <div id="boardMessage">คลิกเลือกตัวหมากของคุณเพื่อดูช่องที่เดินได้</div>
    <div class="rule-hint" id="boardRuleHint">กติกามาตรฐานสากล: เดินสลับตา • กด "หยุดเกม" เพื่อรับเงินจากคะแนนที่ทำได้ • หากกดออกจากห้อง คะแนนรอบนี้จะหายฟรี!</div>
   </div>
  </div>
 </div>
</main>

<div id="adminModal" class="modal-backdrop hidden">
 <div class="modal-card">
  <div class="modal-top">
   <div class="modal-title">🛡️ ระบบผู้ดูแลระบบ (ADMIN CONTROL CENTER)</div>
   <button id="btnCloseAdmin" class="chat-close-btn">✕ ปิด</button>
  </div>

  <div id="adminStatusMsg" style="font-size:13px;font-weight:800;min-height:20px;margin-bottom:10px;color:#7ef2b2"></div>

  <div class="admin-box">
   <h4>💰 เสกเงินให้ผู้ใช้ / โอนเงินให้ผู้ใช้ (ระบุชื่อผู้ใช้ + จำนวนเงิน + ตกลง)</h4>
   <div class="admin-inline-form">
    <div class="auth-field" style="margin-bottom:0">
     <label for="adminMoneyUser">ชื่อผู้ใช้ (Username)</label>
     <input id="adminMoneyUser" class="auth-input" placeholder="เช่น player01">
    </div>
    <div class="auth-field" style="margin-bottom:0">
     <label for="adminMoneyAmount">จำนวนเงิน (บาท)</label>
     <input id="adminMoneyAmount" type="number" step="0.01" class="auth-input" placeholder="เช่น 50000">
    </div>
    <div style="display:flex;gap:6px;flex-wrap:wrap">
     <button id="btnAdminSpawnMoney" class="ai-btn">✨ เสกเงิน (ตกลง)</button>
     <button id="btnAdminTransferMoney" class="primary">💸 โอนเงินให้ (ตกลง)</button>
    </div>
   </div>
  </div>

  <div class="admin-box">
   <h4>⚡ จัดการบัญชีโปร (เล่นอัตโนมัติทุกเกม / แทงลงทุกรูป / ช่วยเดินชนะ)</h4>
   <div class="admin-inline-form">
    <div class="auth-field" style="margin-bottom:0">
     <label for="adminProUser">ชื่อผู้ใช้ (Username)</label>
     <input id="adminProUser" class="auth-input" placeholder="เช่น player01">
    </div>
    <div class="auth-field" style="margin-bottom:0">
     <label for="adminProPass">รหัสผ่าน (ถ้าต้องการสร้างบัญชีโปรใหม่)</label>
     <input id="adminProPass" type="text" class="auth-input" placeholder="เว้นว่างหากปรับบัญชีที่มีอยู่">
    </div>
    <div style="display:flex;gap:6px;flex-wrap:wrap">
     <button id="btnAdminGrantPro" class="pro-auto-toggle-btn">⚡ เปิด/สร้างบัญชีโปร (ตกลง)</button>
     <button id="btnAdminRevokePro" class="danger">ถอดโปร</button>
    </div>
   </div>
  </div>

  <div class="admin-box" style="margin-bottom:0">
   <h4>📋 รายชื่อสมาชิกในระบบ</h4>
   <div style="overflow-x:auto">
    <table class="admin-user-table">
     <thead>
      <tr>
       <th>ชื่อผู้ใช้</th>
       <th>ชื่อในเกม</th>
       <th>ยอดเงิน</th>
       <th>สถานะโปร</th>
       <th>จัดการด่วน</th>
      </tr>
     </thead>
     <tbody id="adminUsersTbody"></tbody>
    </table>
   </div>
  </div>
 </div>
</div>

<div id="goldShopModal" class="modal-backdrop hidden">
 <div class="modal-card">
  <div class="modal-top">
   <div class="modal-title">🪙 ร้านค้าทองคำ NEXORA (จำลองในเว็บไซต์)</div>
   <button id="btnCloseGoldShop" class="chat-close-btn">✕ ปิด</button>
  </div>
  <div class="live-ticker-box" style="margin-bottom:10px">
   <div class="live-ticker-row">
    <span>ยอดเงินของคุณ: <b id="shopBalanceTxt" style="color:var(--gold);font-size:15px">0.00 บาท</b></span>
    <span class="ticker-badge">เปลี่ยนราคาทุกๆ 1 วัน • สูงสุดไม่เกิน 1,000,000 บาท/บาท</span>
   </div>
   <div class="live-ticker-row" style="margin-top:6px">
    <span>เรทซื้อทอง (1 บาท): <b id="shopBahtBuy" style="color:#ffd97d">50,000.00</b> บาท</span>
    <span>เรทขายคืน (1 บาท): <b id="shopBahtSell" style="color:#8cf5be">50,000.00</b> บาท</span>
   </div>
  </div>
  <div id="goldShopMsg" style="font-size:13px;font-weight:700;min-height:20px;margin-bottom:6px;color:#7ef2b2"></div>

  <div class="gold-cat-title">⚖️ หมวดน้ำหนักกรัม (0.03 กรัม – 1 กรัม)</div>
  <div id="goldGramGrid" class="gold-grid"></div>

  <div class="gold-cat-title">👑 หมวดน้ำหนักบาททองคำ (1 บาท – 10 บาท)</div>
  <div id="goldBahtGrid" class="gold-grid"></div>
 </div>
</div>

<div id="goldVaultModal" class="modal-backdrop hidden">
 <div class="modal-card">
  <div class="modal-top">
   <div class="modal-title">🏦 คลังทองคำของคุณ (ดาวน์โหลดรูปทอง หรือ ขายคืนเป็นเงิน)</div>
   <button id="btnCloseGoldVault" class="chat-close-btn">✕ ปิด</button>
  </div>
  <div class="live-ticker-box" style="margin-bottom:12px">
   <div class="live-ticker-row">
    <span>ยอดเงินปัจจุบัน: <b id="vaultBalanceTxt" style="color:var(--gold);font-size:15px">0.00 บาท</b></span>
    <span>เรทขายคืนปัจจุบัน (1 บาท): <b id="vaultBahtSell" style="color:#8cf5be">50,000.00</b> บาท</span>
   </div>
  </div>
  <div id="goldVaultMsg" style="font-size:13px;font-weight:700;min-height:20px;margin-bottom:8px;color:#7ef2b2"></div>
  <div id="goldVaultList" class="vault-list">
   <div style="color:var(--muted);font-size:13px">ยังไม่มีทองในคลัง กดปุ่ม "ซื้อทอง" เพื่อสะสมทองได้เลย</div>
  </div>
 </div>
</div>

<button id="vaultBottomBar" class="vault-bottom-bar hidden" title="เปิดดูคลังทอง ดาวน์โหลดรูปทอง หรือขายเป็นเงิน">
 <span>🏦 คลังทอง</span>
 <span id="vaultCountBadge" class="chat-badge">0</span>
</button>

<div id="centerChatPopup" class="center-chat-popup hidden">
 <div class="center-popup-sender">
  <span id="centerPopupSender">💬 เพื่อนส่งข้อความมา!</span>
  <button id="btnCloseCenterPopup" class="chat-close-btn">✕ ปิด</button>
 </div>
 <div id="centerPopupBody" class="center-popup-msg"></div>
 <div class="center-popup-reply-row">
  <input id="centerPopupReplyInput" class="center-popup-input" maxlength="300" placeholder="พิมพ์ตอบกลับทันที..." autocomplete="off">
  <button id="centerPopupReplyBtn" class="chat-send-btn">ตอบกลับ</button>
 </div>
</div>

<div id="chatDrawer" class="in-stage-chat-box hidden">
 <div class="chat-header">
  <div class="chat-header-title">
   <span class="chat-online-dot"></span>
   <span id="chatRoomTitle">แชทห้องเกม</span>
  </div>
  <button id="chatCloseBtn" class="chat-close-btn">✕ ย่อ</button>
 </div>
 <div id="chatMessages" class="chat-messages">
  <div class="chat-empty">ส่งข้อความหรือรูปภาพคุยกับเพื่อนได้ทันที</div>
 </div>
 <div class="chat-quick-bar">
  <button class="chat-quick-chip" data-q="สวยมาก! 👏">สวยมาก! 👏</button>
  <button class="chat-quick-chip" data-q="ตาคุณแล้ว ♟️">ตาคุณแล้ว ♟️</button>
  <button class="chat-quick-chip" data-q="พร้อมยัง? 🔥">พร้อมยัง? 🔥</button>
  <button class="chat-quick-chip" data-q="เกมตึงมาก! 😱">เกมตึงมาก! 😱</button>
 </div>
 <div class="chat-input-area">
  <input type="file" id="chatImageInput" accept="image/*" class="hidden">
  <button id="chatPickImgBtn" class="chat-img-btn" title="ส่งรูปภาพ">🖼️</button>
  <input id="chatTextInput" class="chat-text-input" maxlength="300" placeholder="พิมพ์ข้อความ..." autocomplete="off">
  <button id="chatSendBtn" class="chat-send-btn">ส่ง</button>
 </div>
</div>

<div id="imgLightbox" class="img-lightbox hidden">
 <img id="imgLightboxSrc" src="" alt="รูปภาพในแชท">
</div>

<script>
(()=>{
"use strict";
const canvas = document.getElementById('table'), ctx = canvas.getContext('2d');
const W = 1200, H = 700, table = {x:95, y:65, w:1010, h:570}, R = 11;

/* Felt surface friction: realistic snooker baize so balls travel a controlled distance and settle cleanly */
const roll = 68.0;
const pockets = [[95,65],[600,65],[1105,65],[95,635],[600,635],[1105,635]];
const POCKET_CAPTURE_RADIUS = 33.5;
const values = {red:1, yellow:2, green:3, brown:4, blue:5, pink:6, black:7};
const colors = {white:'#f5f2df', red:'#d72d32', yellow:'#f5d33d', green:'#16854c', brown:'#8a522f', blue:'#347bd0', pink:'#ed9ab5', black:'#17191b'};

/* Auth, Admin & Pro State */
let authToken = localStorage.getItem('nexora_token') || '';
let currentUser = null;
let isProAccount = false;
let isAdminAccount = false;
let proAutoEnabled = false;
let proAutoTimer = null;
let userBalance = 0;
let vaultItems = [];
let matchSettled = false;

/* Daily Gold Market State */
const GRAMS_PER_BAHT = 15.244;
let goldMarket = {
 baht_buy: 50000.0,
 baht_sell: 50000.0,
 max_baht_price: 1000000.0
};

let selectedLobbyGameType = 'snooker';
let roomGameType = 'snooker';
let roomCode = null;
let myRole = 0;
let playerId = 'p_' + Math.random().toString(36).slice(2, 10);
let playerNames = ['ผู้เล่น 1', 'ผู้เล่น 2'];
let gameMode = 'online';
let aiDifficulty = 'medium';
let rule = '6';
let pollTimer = null;
let isSyncing = false;
let lastShotSeq = 0;
let stateVersion = 0;
let isExpanded = false;
let isBoardExpanded = false;
let viewMode = 'cue3d';

/* Board Game State (Chess & Checkers) */
let boardState = [];
let boardTurn = 0;
let boardSelected = null;
let boardValidMoves = [];
let boardLastMove = null;
let boardCaptured = [[], []];
let boardWinner = null;
let boardFlip = false;
let boardMustContinue = null;

/* Chat State */
let chatOpen = false;
let lastChatId = 0;
let unreadChatCount = 0;
let centerPopupTimer = null;
let renderedChatIds = new Set();

/* Snooker 360° Table Orbit & Camera State */
let stancePhase = 'rail_spectate';
let stanceProgress = 0;
let railOrbitAngle = Math.PI / 2;
let railHeight = 520;
let railRadiusX = 1180;
let railRadiusY = 920;
let camPos = {x: table.x + table.w * 0.5, y: table.y + table.h + 920, z: 520};
let camYaw = -Math.PI / 2;
let camPitch = 0.44;
let shotStartCam = null;

/* Global full-screen 360° orbit drag after shot so dragging anywhere on screen orbits freely */
let globalOrbitDrag = null;

let chalkLevel = 100;
let chalkAnim = 0;
let miscueShake = 0;
let isActivelyTouchingShot = false;

let balls = [], scores = [0, 0], player = 0;
let moving = false, drag = null, power = 55, guide = true, sound = true;
let aimAngle = 0;
let aim = {x: 400, y: 350};
let remoteAim = null;
let onRed = true, targetColor = 'red', firstHit = null, potted = [], lastReplay = [], replayTimer = null;
let stats = {shots:0, pots:0, fouls:0};
let audioCtx = null, noiseBuffer = null, aiTimeout = null, shotFrames = [];

const $ = id => document.getElementById(id);
function say(s){ $('message').textContent = s; }
function sayBoard(s){ $('boardMessage').textContent = s; }
function isMyTurnNow(){
 return (gameMode === 'ai' && player === 0) || (gameMode === 'online' && player === myRole);
}
function isMyBoardTurn(){
 if(boardWinner !== null) return false;
 return (gameMode === 'ai' && boardTurn === 0) || (gameMode === 'online' && boardTurn === myRole);
}

function canOrbitTable360Now(){
 return !moving && !isMyTurnNow() && !$('gameScreen').classList.contains('hidden');
}

function fmtMoney(num){
 return Number(num || 0).toLocaleString('th-TH', {minimumFractionDigits: 2, maximumFractionDigits: 2});
}

function updateBalanceUI(bal){
 userBalance = Number(bal || 0);
 $('topBalanceVal').textContent = fmtMoney(userBalance);
 $('shopBalanceTxt').textContent = fmtMoney(userBalance) + ' บาท';
 $('vaultBalanceTxt').textContent = fmtMoney(userBalance) + ' บาท';
}

function syncAimPowerHud(){
 const showHud = isMyTurnNow() && !moving && (isActivelyTouchingShot || (drag && drag.mode !== 'orbit360') || !!pullDragState);
 $('aimPowerHud').classList.toggle('hidden', !showHud);
 $('aimPowerHudVal').textContent = power + '%';
}

function getMyCurrentMatchPoints(){
 if(roomGameType === 'chess' || roomGameType === 'checkers'){
  return Number((boardCaptured[myRole] || []).length) * 2;
 }
 return Number(scores[myRole] || 0);
}

async function handleStopGameCashout(){
 ensureAudio();
 if(!roomCode || matchSettled) return;

 const myPts = getMyCurrentMatchPoints();
 const moneyToEarn = Math.round((myPts / 2.0) * 10000.0 * 100) / 100;

 if(!confirm('ยืนยัน "หยุดเกม" เพื่อสรุปคะแนนและรับเงินทันที?\nคะแนนของคุณ: ' + myPts + ' แต้ม (เรท 2 แต้ม = 10,000 บาท)\nเงินที่จะได้รับเข้ากระเป๋า: ' + fmtMoney(moneyToEarn) + ' บาท')){
  return;
 }

 matchSettled = true;
 moving = false;
 clearTimeout(aiTimeout);
 clearTimeout(proAutoTimer);

 if(currentUser && myPts > 0){
  try {
   const res = await api('/api/claim_points', {
    token: authToken,
    points: myPts,
    roomCode
   });
   if(res.ok){
    updateBalanceUI(res.balance);
   }
  } catch(e){}
 }

 const doneMsg = '⏹ หยุดเกมและสรุปผลแล้ว! คุณได้ ' + myPts + ' แต้ม -> รับเงิน ' + fmtMoney(moneyToEarn) + ' บาท เข้าบัญชีเรียบร้อย';
 if(roomGameType === 'chess' || roomGameType === 'checkers'){
  boardWinner = myRole;
  sayBoard(doneMsg);
  renderBoardUI();
 } else {
  say(doneMsg);
  updateUI();
  pushStateToServer({message: doneMsg});
 }
}

$('btnStopCashoutSnooker').onclick = handleStopGameCashout;
$('btnStopCashoutBoard').onclick = handleStopGameCashout;

function updateProButtonsUI(){
 $('btnProSnooker').classList.toggle('hidden', !isProAccount);
 $('btnProBoard').classList.toggle('hidden', !isProAccount);

 const labelSnooker = proAutoEnabled ? '⚡ โปรแทงลงอัตโนมัติ: เปิด' : '⚡ โปรแทงลงอัตโนมัติ: ปิด';
 const labelBoard = roomGameType === 'chess'
  ? (proAutoEnabled ? '⚡ โปรหมากรุกชนะอัตโนมัติ: เปิด' : '⚡ โปรหมากรุกชนะอัตโนมัติ: ปิด')
  : (proAutoEnabled ? '⚡ โปรหมากฮอสชนะอัตโนมัติ: เปิด' : '⚡ โปรหมากฮอสชนะอัตโนมัติ: ปิด');

 $('btnProSnooker').textContent = labelSnooker;
 $('btnProSnooker').classList.toggle('active-pro', proAutoEnabled);
 $('btnProBoard').textContent = labelBoard;
 $('btnProBoard').classList.toggle('active-pro', proAutoEnabled);
}

function toggleProAuto(){
 if(!isProAccount) return;
 ensureAudio();
 proAutoEnabled = !proAutoEnabled;
 updateProButtonsUI();
 if(proAutoEnabled){
  playChalkSFX();
  say('⚡ เปิดระบบโปรอัตโนมัติแล้ว • เล็งลงทุกรูปและแทงให้อัตโนมัติ');
  sayBoard('⚡ เปิดระบบโปรช่วยเดินชนะอัตโนมัติแล้ว • คำนวณตาเดินกินและรุกชนะให้ทันที');
  scheduleProAutoTick(250);
 } else {
  clearTimeout(proAutoTimer);
  say('ปิดระบบโปรอัตโนมัติแล้ว');
  sayBoard('ปิดระบบโปรอัตโนมัติแล้ว');
 }
}

$('btnProSnooker').onclick = toggleProAuto;
$('btnProBoard').onclick = toggleProAuto;

function findBestSnookerShot(){
 const c = cue();
 if(!c) return null;
 let targets = balls.filter(b => b.active && b.color !== 'white');
 if(!targets.length) return null;

 let bestScore = -1e9;
 let bestShot = null;

 for(const t of targets){
  for(const [px, py] of pockets){
   const toPocketX = px - t.x;
   const toPocketY = py - t.y;
   const distP = Math.hypot(toPocketX, toPocketY) || 1;
   const ghostX = t.x - (toPocketX / distP) * (R * 1.92);
   const ghostY = t.y - (toPocketY / distP) * (R * 1.92);
   const shotX = ghostX - c.x;
   const shotY = ghostY - c.y;
   const distC = Math.hypot(shotX, shotY) || 1;

   const uShotX = shotX / distC;
   const uShotY = shotY / distC;
   const uPotX = toPocketX / distP;
   const uPotY = toPocketY / distP;

   const cutAlignment = (uShotX * uPotX) + (uShotY * uPotY);
   if(cutAlignment < 0.15) continue;

   let blocked = false;
   for(const other of balls){
    if(!other.active || other.color === 'white' || other === t) continue;
    const proj = (other.x - c.x) * uShotX + (other.y - c.y) * uShotY;
    if(proj > 0 && proj < distC){
     const perp = Math.abs((other.x - c.x) * (-uShotY) + (other.y - c.y) * uShotX);
     if(perp < R * 2.05){
      blocked = true;
      break;
     }
    }
   }
   if(blocked) continue;

   const scoreVal = cutAlignment * 250 - distP * 0.12 - distC * 0.08 + (values[t.color] || 1) * 18;
   if(scoreVal > bestScore){
    bestScore = scoreVal;
    const calcPwr = Math.max(42, Math.min(88, Math.round(40 + (distC + distP) * 0.045)));
    bestShot = {dx: shotX, dy: shotY, power: calcPwr};
   }
  }
 }

 if(!bestShot){
  const t = targets[0];
  const dx = t.x - c.x;
  const dy = t.y - c.y;
  const dist = Math.hypot(dx, dy) || 1;
  bestShot = {
   dx,
   dy,
   power: Math.max(44, Math.min(84, Math.round(42 + dist * 0.05)))
  };
 }
 return bestShot;
}

function findBestProBoardMove(){
 const side = boardTurn === 0 ? 'w' : 'b';
 const oppSide = side === 'w' ? 'b' : 'w';
 const candidates = [];

 const mustCap = !!boardMustContinue || (roomGameType === 'checkers' && sideHasAnyCheckersCapture(boardState, side));

 for(let r = 0; r < 8; r++){
  for(let c = 0; c < 8; c++){
   if(boardMustContinue && (boardMustContinue.r !== r || boardMustContinue.c !== c)) continue;
   const p = boardState[r][c];
   if(p && p[0] === side){
    const mvs = roomGameType === 'chess'
     ? getChessMoves(boardState, r, c)
     : getCheckersPieceMoves(boardState, r, c, mustCap);
    for(const m of mvs){
     candidates.push({fromR: r, fromC: c, move: m});
    }
   }
  }
 }
 if(!candidates.length) return null;

 const pieceScore = {P: 100, N: 320, B: 335, R: 520, Q: 950, K: 100000, M: 220};
 let bestScore = -1e9;
 let bestItem = candidates[0];

 for(const item of candidates){
  let sc = 0;
  const piece = boardState[item.fromR][item.fromC];

  if(item.move.caps && item.move.caps.length){
   for(const [cr, cc] of item.move.caps){
    const cp = boardState[cr][cc];
    sc += (cp ? (pieceScore[cp[1]] || 250) : 250) * 3;
   }
  }
  if(item.move.promo) sc += 850;

  if(roomGameType === 'chess'){
   const simB = boardState.map(row => row.slice());
   simB[item.fromR][item.fromC] = '';
   for(const [cr, cc] of (item.move.caps || [])) simB[cr][cc] = '';
   simB[item.toR][item.toC] = item.move.promo ? (side + 'Q') : piece;

   const oppKing = oppSide + 'K';
   const kingStillAlive = simB.some(row => row.includes(oppKing));
   if(!kingStillAlive) sc += 500000;

   const nextMoves = getChessMoves(simB, item.toR, item.toC);
   for(const nm of nextMoves){
    if(simB[nm.toR][nm.toC] === oppKing) sc += 2500;
   }
   const centerDist = Math.abs(3.5 - item.toR) + Math.abs(3.5 - item.toC);
   sc += (7 - centerDist) * 12;
  } else {
   if(piece[1] === 'M'){
    sc += (side === 'w' ? (7 - item.toR) : item.toR) * 18;
   }
   for(let rr = 0; rr < 8; rr++){
    for(let cc = 0; cc < 8; cc++){
     if(boardState[rr][cc] && boardState[rr][cc][0] === oppSide){
      const d = Math.hypot(rr - item.toR, cc - item.toC);
      sc += Math.max(0, 25 - d * 2.5);
     }
    }
   }
  }

  sc += Math.random() * 4;
  if(sc > bestScore){
   bestScore = sc;
   bestItem = item;
  }
 }

 return bestItem;
}

function scheduleProAutoTick(delayMs = 450){
 clearTimeout(proAutoTimer);
 if(!proAutoEnabled || !isProAccount || !roomCode) return;

 proAutoTimer = setTimeout(async () => {
  if(!proAutoEnabled || !isProAccount || !roomCode) return;
  if(roomGameType === 'snooker'){
   if(!moving && isMyTurnNow() && !matchSettled){
    chalkLevel = 100;
    updateChalkUI();
    const shot = findBestSnookerShot();
    if(shot){
     aimAngle = Math.atan2(shot.dy, shot.dx);
     setPowerValue(shot.power);
     stancePhase = 'bending_to_cue';
     await new Promise(r => setTimeout(r, 220));
     if(proAutoEnabled && !moving && isMyTurnNow()){
      triggerShot(shot.dx, shot.dy, shot.power);
     }
    }
   }
  } else if(roomGameType === 'chess' || roomGameType === 'checkers'){
   if(isMyBoardTurn() && boardWinner === null){
    const chosen = findBestProBoardMove();
    if(chosen){
     boardSelected = {r: chosen.fromR, c: chosen.fromC};
     boardValidMoves = getValidMovesForCell(chosen.fromR, chosen.fromC);
     renderBoardUI();
     await new Promise(r => setTimeout(r, 220));
     if(proAutoEnabled && isMyBoardTurn() && boardWinner === null){
      await executeBoardMove(chosen.fromR, chosen.fromC, chosen.move, false);
     }
    }
   }
  }
  scheduleProAutoTick(450);
 }, delayMs);
}

document.querySelectorAll('.game-type-card').forEach(card => {
 card.onclick = () => {
  document.querySelectorAll('.game-type-card').forEach(c => c.classList.remove('selected'));
  card.classList.add('selected');
  selectedLobbyGameType = card.dataset.gtype || 'snooker';
  $('snookerRuleRow').classList.toggle('hidden', selectedLobbyGameType !== 'snooker');
 };
});

function calcItemBuyPrice(item){
 const bahtRate = Number(goldMarket.baht_buy || 50000);
 if(item.unit === 'บาท'){
  return Math.round(bahtRate * item.weight * 100) / 100;
 }
 const gramRate = bahtRate / GRAMS_PER_BAHT;
 return Math.max(1, Math.round(gramRate * item.weight * 100) / 100);
}

function calcItemSellPrice(item){
 const bahtSellRate = Number(goldMarket.baht_sell || 50000);
 const w = Number(item.weight_val ?? item.weight ?? 0);
 const u = item.unit;
 if(u === 'บาท'){
  return Math.round(bahtSellRate * w * 100) / 100;
 }
 const gramSellRate = bahtSellRate / GRAMS_PER_BAHT;
 return Math.max(1, Math.round(gramSellRate * w * 100) / 100);
}

function updateMarketTickerUI(){
 $('lobbyGoldBuy').textContent = fmtMoney(goldMarket.baht_buy);
 $('lobbyGoldSell').textContent = fmtMoney(goldMarket.baht_sell);
 $('shopBahtBuy').textContent = fmtMoney(goldMarket.baht_buy);
 $('shopBahtSell').textContent = fmtMoney(goldMarket.baht_sell);
 $('vaultBahtSell').textContent = fmtMoney(goldMarket.baht_sell);

 if(!$('goldShopModal').classList.contains('hidden')){
  renderGoldShop();
 }
 if(!$('goldVaultModal').classList.contains('hidden')){
  renderGoldVault();
 }
}

async function refreshGoldMarket(){
 try {
  const res = await api('/api/gold/market');
  if(res && res.ok && res.market){
   goldMarket = res.market;
   updateMarketTickerUI();
  }
 } catch(e){}
}

const GOLD_GRAM_ITEMS = [
 {key:'g_003', label:'0.03 กรัม', weight:0.03, unit:'กรัม', purity:'99.99%', stamp:'NEXORA 999.9 • FINE GOLD'},
 {key:'g_005', label:'0.05 กรัม', weight:0.05, unit:'กรัม', purity:'99.99%', stamp:'NEXORA 999.9 • BULLION'},
 {key:'g_010', label:'0.1 กรัม', weight:0.1, unit:'กรัม', purity:'99.99%', stamp:'NEXORA 999.9 • ROYAL MINT'},
 {key:'g_020', label:'0.2 กรัม', weight:0.2, unit:'กรัม', purity:'99.99%', stamp:'NEXORA 999.9 • ROYAL MINT'},
 {key:'g_030', label:'0.3 กรัม', weight:0.3, unit:'กรัม', purity:'99.99%', stamp:'NEXORA 999.9 • ROYAL MINT'},
 {key:'g_050', label:'0.5 กรัม', weight:0.5, unit:'กรัม', purity:'99.99%', stamp:'NEXORA 999.9 • CASINO GOLD'},
 {key:'g_100', label:'1 กรัม', weight:1.0, unit:'กรัม', purity:'99.99%', stamp:'NEXORA 999.9 • 1G BAR'},
];

const GOLD_BAHT_ITEMS = [
 {key:'b_1', label:'1 บาททองคำ', weight:1, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 1 บาท'},
 {key:'b_2', label:'2 บาททองคำ', weight:2, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 2 บาท'},
 {key:'b_3', label:'3 บาททองคำ', weight:3, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 3 บาท'},
 {key:'b_4', label:'4 บาททองคำ', weight:4, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 4 บาท'},
 {key:'b_5', label:'5 บาททองคำ', weight:5, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 5 บาท'},
 {key:'b_6', label:'6 บาททองคำ', weight:6, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 6 บาท'},
 {key:'b_7', label:'7 บาททองคำ', weight:7, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 7 บาท'},
 {key:'b_8', label:'8 บาททองคำ', weight:8, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 8 บาท'},
 {key:'b_9', label:'9 บาททองคำ', weight:9, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 9 บาท'},
 {key:'b_10', label:'10 บาททองคำ', weight:10, unit:'บาท', purity:'96.5%', stamp:'NEXORA 96.5% • ทองคำแท่ง 10 บาท'},
];

function renderGoldShop(){
 const gramEl = $('goldGramGrid');
 const bahtEl = $('goldBahtGrid');
 gramEl.innerHTML = '';
 bahtEl.innerHTML = '';

 function makeCard(item){
  const buyPrice = calcItemBuyPrice(item);
  const sellEst = calcItemSellPrice(item);
  const div = document.createElement('div');
  div.className = 'gold-item';
  div.innerHTML = '<div class="gold-bar-preview"><small>' + item.purity + '</small><span>' + item.label + '</span></div>' +
   '<div class="gold-weight-txt">' + item.label + '</div>' +
   '<div class="gold-meta-txt">ความบริสุทธิ์ ' + item.purity + '</div>' +
   '<div class="gold-price-txt">ซื้อ ' + fmtMoney(buyPrice) + ' บาท</div>' +
   '<div class="gold-sell-est">ขายคืน ~' + fmtMoney(sellEst) + ' บาท</div>';
  const btn = document.createElement('button');
  btn.className = 'gold-buy-btn';
  btn.textContent = 'ซื้อทองนี้';
  btn.onclick = () => buyGoldItem(item);
  div.appendChild(btn);
  return div;
 }

 GOLD_GRAM_ITEMS.forEach(it => gramEl.appendChild(makeCard(it)));
 GOLD_BAHT_ITEMS.forEach(it => bahtEl.appendChild(makeCard(it)));
}

async function buyGoldItem(item){
 ensureAudio();
 $('goldShopMsg').textContent = '';
 try {
  const res = await api('/api/gold/buy', {
   token: authToken,
   item
  });
  if(res.ok){
   if(res.market) goldMarket = res.market;
   updateMarketTickerUI();
   updateBalanceUI(res.balance);
   vaultItems = res.vault || [];
   updateVaultCountBadge();
   $('goldShopMsg').style.color = '#7ef2b2';
   $('goldShopMsg').textContent = 'ซื้อ ' + item.label + ' (' + item.purity + ') สำเร็จ! บันทึกลงคลังทองเรียบร้อย';
   playChalkSFX();
  } else {
   $('goldShopMsg').style.color = '#ff8080';
   $('goldShopMsg').textContent = res.error || 'ซื้อทองไม่สำเร็จ';
  }
 } catch(e){
  $('goldShopMsg').style.color = '#ff8080';
  $('goldShopMsg').textContent = 'เกิดข้อผิดพลาดในการเชื่อมต่อ';
 }
}

async function sellGoldItem(item){
 ensureAudio();
 $('goldVaultMsg').textContent = '';
 const sellVal = calcItemSellPrice(item);
 try {
  const res = await api('/api/gold/sell', {
   token: authToken,
   goldId: item.id
  });
  if(res.ok){
   if(res.market) goldMarket = res.market;
   updateMarketTickerUI();
   updateBalanceUI(res.balance);
   vaultItems = res.vault || [];
   updateVaultCountBadge();
   renderGoldVault();
   $('goldVaultMsg').style.color = '#7ef2b2';
   $('goldVaultMsg').textContent = 'ขาย ' + item.label + ' เป็นเงิน ' + fmtMoney(res.soldAmount ?? sellVal) + ' บาท เรียบร้อยแล้ว!';
   playChalkSFX();
  } else {
   $('goldVaultMsg').style.color = '#ff8080';
   $('goldVaultMsg').textContent = res.error || 'ขายทองไม่สำเร็จ';
  }
 } catch(e){
  $('goldVaultMsg').style.color = '#ff8080';
  $('goldVaultMsg').textContent = 'เกิดข้อผิดพลาดในการเชื่อมต่อ';
 }
}

function updateVaultCountBadge(){
 $('vaultCountBadge').textContent = String(vaultItems.length);
}

function renderVaultCanvasPreview(targetCanvas, item){
 const c = targetCanvas;
 const gctx = c.getContext('2d');
 const cw = c.width, ch = c.height;
 gctx.clearRect(0, 0, cw, ch);

 const bg = gctx.createLinearGradient(0, 0, cw, ch);
 bg.addColorStop(0, '#18241e');
 bg.addColorStop(1, '#0d1411');
 gctx.fillStyle = bg;
 gctx.fillRect(0, 0, cw, ch);

 gctx.strokeStyle = 'rgba(226,189,104,0.45)';
 gctx.lineWidth = 3;
 gctx.strokeRect(10, 10, cw - 20, ch - 20);

 const barX = 36, barY = 48, barW = cw - 72, barH = 112;
 const goldGrad = gctx.createLinearGradient(barX, barY, barX + barW, barY + barH);
 goldGrad.addColorStop(0, '#e8be53');
 goldGrad.addColorStop(0.22, '#fff2b2');
 goldGrad.addColorStop(0.5, '#d19b24');
 goldGrad.addColorStop(0.78, '#fff0a8');
 goldGrad.addColorStop(1, '#b88214');

 gctx.fillStyle = 'rgba(0,0,0,0.55)';
 gctx.beginPath(); gctx.roundRect(barX + 5, barY + 7, barW, barH, 12); gctx.fill();

 gctx.fillStyle = goldGrad;
 gctx.strokeStyle = '#ffe89e';
 gctx.lineWidth = 2.5;
 gctx.beginPath(); gctx.roundRect(barX, barY, barW, barH, 12); gctx.fill(); gctx.stroke();

 gctx.strokeStyle = 'rgba(120, 74, 0, 0.35)';
 gctx.lineWidth = 1.5;
 gctx.strokeRect(barX + 8, barY + 8, barW - 16, barH - 16);

 gctx.fillStyle = '#3d2400';
 gctx.textAlign = 'center';
 gctx.font = '900 13px sans-serif';
 gctx.fillText(item.stamp || 'NEXORA BULLION', cw / 2, barY + 32);

 gctx.font = '900 26px sans-serif';
 gctx.fillText(item.label + '  •  ' + item.purity, cw / 2, barY + 68);

 gctx.font = 'bold 12px monospace';
 gctx.fillText('S/N: ' + item.serial_no, cw / 2, barY + 95);

 gctx.fillStyle = '#f4d88d';
 gctx.font = 'bold 13px sans-serif';
 gctx.fillText('NEXORA GOLD VAULT • น้ำหนัก ' + item.label + ' • ความบริสุทธิ์ ' + item.purity, cw / 2, ch - 24);
 gctx.textAlign = 'left';
}

function downloadGoldImage(item){
 const dlCanvas = document.createElement('canvas');
 dlCanvas.width = 640;
 dlCanvas.height = 340;
 renderVaultCanvasPreview(dlCanvas, item);
 const link = document.createElement('a');
 link.download = 'NEXORA-Gold-' + item.serial_no + '.png';
 link.href = dlCanvas.toDataURL('image/png');
 link.click();
}

function renderGoldVault(){
 const listEl = $('goldVaultList');
 listEl.innerHTML = '';
 if(!vaultItems.length){
  listEl.innerHTML = '<div style="color:var(--muted);font-size:13px">ยังไม่มีทองในคลัง กดปุ่ม "ซื้อทอง" เพื่อสะสมทองได้เลย</div>';
  return;
 }
 for(const item of vaultItems){
  const curSellPrice = calcItemSellPrice(item);
  const card = document.createElement('div');
  card.className = 'vault-card';

  const prevC = document.createElement('canvas');
  prevC.width = 320;
  prevC.height = 175;
  prevC.style.width = '100%';
  prevC.style.height = 'auto';
  prevC.style.borderRadius = '10px';
  renderVaultCanvasPreview(prevC, item);
  card.appendChild(prevC);

  const info = document.createElement('div');
  info.style.fontSize = '12px';
  info.style.color = '#dce8e2';
  info.innerHTML = '<div style="font-weight:900;color:var(--gold);font-size:14px">' + item.label + ' (' + item.purity + ')</div>' +
   '<div>ตราปั๊ม: ' + item.stamp + '</div>' +
   '<div>เลขที่ทอง: <span style="font-family:monospace">' + item.serial_no + '</span></div>' +
   '<div style="color:#8cf5be;font-weight:800;margin-top:3px">ราคารับขายคืนตอนนี้: ' + fmtMoney(curSellPrice) + ' บาท</div>';
  card.appendChild(info);

  const actions = document.createElement('div');
  actions.className = 'vault-actions';

  const dlBtn = document.createElement('button');
  dlBtn.className = 'vault-dl-btn';
  dlBtn.textContent = '⬇ โหลดรูปทอง';
  dlBtn.onclick = () => downloadGoldImage(item);

  const sellBtn = document.createElement('button');
  sellBtn.className = 'vault-sell-btn';
  sellBtn.textContent = '💸 ขายเป็นเงิน';
  sellBtn.onclick = () => sellGoldItem(item);

  actions.appendChild(dlBtn);
  actions.appendChild(sellBtn);
  card.appendChild(actions);

  listEl.appendChild(card);
 }
}

$('btnOpenGoldShop').onclick = async () => {
 ensureAudio();
 $('goldShopMsg').textContent = '';
 await refreshGoldMarket();
 renderGoldShop();
 $('goldShopModal').classList.remove('hidden');
};
$('btnCloseGoldShop').onclick = () => $('goldShopModal').classList.add('hidden');

$('vaultBottomBar').onclick = async () => {
 ensureAudio();
 $('goldVaultMsg').textContent = '';
 await refreshGoldMarket();
 try {
  const res = await api('/api/gold/vault', {token: authToken});
  if(res.ok){
   if(res.market) goldMarket = res.market;
   vaultItems = res.vault || [];
   updateBalanceUI(res.balance);
   updateVaultCountBadge();
   updateMarketTickerUI();
  }
 } catch(e){}
 renderGoldVault();
 $('goldVaultModal').classList.remove('hidden');
};
$('btnCloseGoldVault').onclick = () => $('goldVaultModal').classList.add('hidden');

async function loadAdminUsers(){
 try {
  const res = await api('/api/admin/users', {token: authToken});
  if(!res.ok) return;
  const tbody = $('adminUsersTbody');
  tbody.innerHTML = '';
  for(const u of (res.users || [])){
   const tr = document.createElement('tr');
   tr.innerHTML = '<td style="font-family:monospace;font-weight:800;color:#fff">' + u.username + '</td>' +
    '<td>' + u.display_name + '</td>' +
    '<td style="color:#ffd97d;font-weight:800">' + fmtMoney(u.balance) + '</td>' +
    '<td>' + (u.is_pro ? '<span class="pro-badge">⚡ PRO</span>' : '<span style="color:var(--muted)">ทั่วไป</span>') + '</td>' +
    '<td><button class="pro-auto-toggle-btn" style="min-height:28px;padding:3px 8px;font-size:11px" onclick="window.__adminQuickPro(\'' + u.username + '\', ' + (u.is_pro ? 0 : 1) + ')">' + (u.is_pro ? 'ถอดโปร' : 'ให้โปร') + '</button></td>';
   tbody.appendChild(tr);
  }
 } catch(e){}
}

window.__adminQuickPro = async (targetUser, proVal) => {
 const res = await api('/api/admin/set_pro', {
  token: authToken,
  targetUsername: targetUser,
  isPro: !!proVal
 });
 if(res.ok){
  $('adminStatusMsg').style.color = '#7ef2b2';
  $('adminStatusMsg').textContent = res.message || 'อัปเดตสถานะโปรเรียบร้อย';
  if(currentUser && currentUser.username === targetUser){
   isProAccount = !!proVal;
   updateProButtonsUI();
  }
  loadAdminUsers();
 }
};

$('btnOpenAdminPanel').onclick = async () => {
 ensureAudio();
 $('adminStatusMsg').textContent = '';
 $('adminModal').classList.remove('hidden');
 await loadAdminUsers();
};
$('btnCloseAdmin').onclick = () => $('adminModal').classList.add('hidden');

$('btnAdminSpawnMoney').onclick = async () => {
 const targetUsername = $('adminMoneyUser').value.trim().toLowerCase();
 const amount = parseFloat($('adminMoneyAmount').value);
 if(!targetUsername || isNaN(amount) || amount <= 0){
  $('adminStatusMsg').style.color = '#ff8080';
  $('adminStatusMsg').textContent = 'กรุณาระบุชื่อผู้ใช้และจำนวนเงินที่มากกว่า 0';
  return;
 }
 const res = await api('/api/admin/spawn_money', {token: authToken, targetUsername, amount});
 if(res.ok){
  $('adminStatusMsg').style.color = '#7ef2b2';
  $('adminStatusMsg').textContent = res.message;
  if(currentUser && currentUser.username === targetUsername){
   updateBalanceUI(res.targetBalance);
  }
  loadAdminUsers();
 } else {
  $('adminStatusMsg').style.color = '#ff8080';
  $('adminStatusMsg').textContent = res.error || 'เสกเงินไม่สำเร็จ';
 }
};

$('btnAdminTransferMoney').onclick = async () => {
 const targetUsername = $('adminMoneyUser').value.trim().toLowerCase();
 const amount = parseFloat($('adminMoneyAmount').value);
 if(!targetUsername || isNaN(amount) || amount <= 0){
  $('adminStatusMsg').style.color = '#ff8080';
  $('adminStatusMsg').textContent = 'กรุณาระบุชื่อผู้ใช้และจำนวนเงินที่มากกว่า 0';
  return;
 }
 const res = await api('/api/admin/transfer_money', {token: authToken, targetUsername, amount});
 if(res.ok){
  $('adminStatusMsg').style.color = '#7ef2b2';
  $('adminStatusMsg').textContent = res.message;
  if(typeof res.adminBalance === 'number') updateBalanceUI(res.adminBalance);
  loadAdminUsers();
 } else {
  $('adminStatusMsg').style.color = '#ff8080';
  $('adminStatusMsg').textContent = res.error || 'โอนเงินไม่สำเร็จ';
 }
};

$('btnAdminGrantPro').onclick = async () => {
 const targetUsername = $('adminProUser').value.trim().toLowerCase();
 const password = $('adminProPass').value;
 if(!targetUsername){
  $('adminStatusMsg').style.color = '#ff8080';
  $('adminStatusMsg').textContent = 'กรุณาระบุชื่อผู้ใช้';
  return;
 }
 const res = await api('/api/admin/set_pro', {
  token: authToken,
  targetUsername,
  password,
  isPro: true
 });
 if(res.ok){
  $('adminStatusMsg').style.color = '#7ef2b2';
  $('adminStatusMsg').textContent = res.message;
  $('adminProPass').value = '';
  if(currentUser && currentUser.username === targetUsername){
   isProAccount = true;
   updateProButtonsUI();
  }
  loadAdminUsers();
 } else {
  $('adminStatusMsg').style.color = '#ff8080';
  $('adminStatusMsg').textContent = res.error || 'ตั้งค่าบัญชีโปรไม่สำเร็จ';
 }
};

$('btnAdminRevokePro').onclick = async () => {
 const targetUsername = $('adminProUser').value.trim().toLowerCase();
 if(!targetUsername) return;
 const res = await api('/api/admin/set_pro', {
  token: authToken,
  targetUsername,
  isPro: false
 });
 if(res.ok){
  $('adminStatusMsg').style.color = '#7ef2b2';
  $('adminStatusMsg').textContent = res.message;
  if(currentUser && currentUser.username === targetUsername){
   isProAccount = false;
   proAutoEnabled = false;
   updateProButtonsUI();
  }
  loadAdminUsers();
 }
};

function setAuthMsg(text, isOk = false){
 const el = $('authMessage');
 el.textContent = text;
 el.className = 'auth-msg ' + (isOk ? 'ok' : 'err');
}

function setLoggedInUser(user, token){
 currentUser = user;
 authToken = token;
 if(token) localStorage.setItem('nexora_token', token);
 else localStorage.removeItem('nexora_token');

 if(user){
  isProAccount = !!user.is_pro;
  isAdminAccount = !!user.is_admin;
  if(!isProAccount){
   proAutoEnabled = false;
   clearTimeout(proAutoTimer);
  }
  playerId = 'u_' + user.username;
  $('topUserDisplay').textContent = user.display_name + ' (@' + user.username + ')';
  $('lobbyWelcomeName').textContent = user.display_name;
  $('headerProBadge').classList.toggle('hidden', !isProAccount);
  $('headerAdminBadge').classList.toggle('hidden', !isAdminAccount);
  $('btnOpenAdminPanel').classList.toggle('hidden', !isAdminAccount);
  $('lobbyProStatusTxt').textContent = isProAccount ? '⚡ (บัญชี PRO พร้อมใช้โปรทุกเกม)' : '';
  $('headerUserInfo').classList.remove('hidden');
  $('headerBalanceInfo').classList.remove('hidden');
  updateBalanceUI(user.balance || 0);
  vaultItems = user.vault || [];
  updateVaultCountBadge();
  updateMarketTickerUI();
  updateProButtonsUI();
  showScreen('lobbyScreen');
 } else {
  isProAccount = false;
  isAdminAccount = false;
  proAutoEnabled = false;
  clearTimeout(proAutoTimer);
  $('headerUserInfo').classList.add('hidden');
  $('headerBalanceInfo').classList.add('hidden');
  $('headerProBadge').classList.add('hidden');
  $('headerAdminBadge').classList.add('hidden');
  $('btnOpenAdminPanel').classList.add('hidden');
  $('vaultBottomBar').classList.add('hidden');
  showScreen('authScreen');
 }
}

$('tabLogin').onclick = () => {
 $('tabLogin').classList.add('active');
 $('tabRegister').classList.remove('active');
 $('loginForm').classList.remove('hidden');
 $('registerForm').classList.add('hidden');
 setAuthMsg('');
};

$('tabRegister').onclick = () => {
 $('tabRegister').classList.add('active');
 $('tabLogin').classList.remove('active');
 $('registerForm').classList.remove('hidden');
 $('loginForm').classList.add('hidden');
 setAuthMsg('');
};

$('loginForm').addEventListener('submit', async e => {
 e.preventDefault();
 ensureAudio();
 setAuthMsg('');
 const username = $('loginUsername').value.trim();
 const password = $('loginPassword').value;
 try {
  const res = await api('/api/login', {username, password});
  if(res.ok){
   if(res.market) goldMarket = res.market;
   $('loginPassword').value = '';
   setLoggedInUser(res.user, res.token);
  } else {
   setAuthMsg(res.error || 'เข้าสู่ระบบไม่สำเร็จ');
  }
 } catch(err){
  setAuthMsg('ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้');
 }
});

$('registerForm').addEventListener('submit', async e => {
 e.preventDefault();
 ensureAudio();
 setAuthMsg('');
 const display_name = $('regDisplayName').value.trim();
 const username = $('regUsername').value.trim();
 const password = $('regPassword').value;
 const confirm = $('regPasswordConfirm').value;

 if(password !== confirm){
  setAuthMsg('รหัสผ่านและยืนยันรหัสผ่านไม่ตรงกัน');
  return;
 }
 try {
  const res = await api('/api/register', {display_name, username, password});
  if(res.ok){
   if(res.market) goldMarket = res.market;
   $('regPassword').value = '';
   $('regPasswordConfirm').value = '';
   setLoggedInUser(res.user, res.token);
  } else {
   setAuthMsg(res.error || 'สมัครสมาชิกไม่สำเร็จ');
  }
 } catch(err){
  setAuthMsg('ไม่สามารถเชื่อมต่อเซิร์ฟเวอร์ได้');
 }
});

$('btnLogout').onclick = async () => {
 if(roomCode){
  leaveRoom(true);
 }
 try {
  await api('/api/logout', {token: authToken});
 } catch(e){}
 setLoggedInUser(null, '');
 setAuthMsg('ออกจากระบบเรียบร้อยแล้ว', true);
};

async function restoreSession(){
 await refreshGoldMarket();
 if(!authToken){
  showScreen('authScreen');
  return;
 }
 try {
  const res = await api('/api/me', {token: authToken});
  if(res.ok && res.user){
   if(res.market) goldMarket = res.market;
   setLoggedInUser(res.user, authToken);
  } else {
   setLoggedInUser(null, '');
  }
 } catch(e){
  showScreen('authScreen');
 }
}

setInterval(() => {
 if(currentUser){
  refreshGoldMarket();
 }
}, 30000);

function playChatNotifySFX(){
 const ctxA = ensureAudio();
 if(!ctxA) return;
 const now = ctxA.currentTime;
 const osc1 = ctxA.createOscillator();
 const osc2 = ctxA.createOscillator();
 const g = ctxA.createGain();
 osc1.type = 'sine';
 osc2.type = 'sine';
 osc1.frequency.setValueAtTime(880, now);
 osc2.frequency.setValueAtTime(1174.66, now + 0.08);
 g.gain.setValueAtTime(0.001, now);
 g.gain.linearRampToValueAtTime(0.28, now + 0.015);
 g.gain.exponentialRampToValueAtTime(0.002, now + 0.25);
 osc1.connect(g);
 osc2.connect(g);
 g.connect(ctxA.destination);
 osc1.start(now);
 osc1.stop(now + 0.09);
 osc2.start(now + 0.08);
 osc2.stop(now + 0.26);
}

function updateUnreadBadge(){
 const showBadge = unreadChatCount > 0 && !chatOpen;
 const txt = unreadChatCount > 99 ? '99+' : String(unreadChatCount);
 [$('badgeChatSnooker'), $('badgeChatBoard')].forEach(badge => {
  if(!badge) return;
  badge.textContent = txt;
  badge.classList.toggle('hidden', !showBadge);
 });
}

function attachChatDrawerToActiveStage(){
 const drawer = $('chatDrawer');
 if(roomGameType === 'chess' || roomGameType === 'checkers'){
  const frame = $('boardStageWrap').querySelector('.board-frame');
  if(frame && drawer.parentElement !== frame) frame.appendChild(drawer);
 } else {
  const stage = $('tableStage');
  if(stage && drawer.parentElement !== stage) stage.appendChild(drawer);
 }
}

function showCenterChatPopup(senderName, text, imageUrl){
 $('centerPopupSender').textContent = '💬 ' + senderName + ' ส่งข้อความมา!';
 const bodyEl = $('centerPopupBody');
 bodyEl.innerHTML = '';
 if(text){
  const p = document.createElement('div');
  p.textContent = text;
  bodyEl.appendChild(p);
 }
 if(imageUrl){
  const img = document.createElement('img');
  img.className = 'center-popup-img';
  img.src = imageUrl;
  img.alt = 'รูปภาพจากเพื่อน';
  bodyEl.appendChild(img);
 }
 $('centerChatPopup').classList.remove('hidden');
 clearTimeout(centerPopupTimer);
 centerPopupTimer = setTimeout(() => {
  $('centerChatPopup').classList.add('hidden');
 }, 7000);
}

function setChatOpen(open){
 chatOpen = open;
 attachChatDrawerToActiveStage();
 $('chatDrawer').classList.toggle('hidden', !open);
 if(open){
  $('centerChatPopup').classList.add('hidden');
  unreadChatCount = 0;
  updateUnreadBadge();
  const box = $('chatMessages');
  box.scrollTop = box.scrollHeight;
  setTimeout(() => $('chatTextInput').focus(), 60);
 }
}

function resetChatState(){
 lastChatId = 0;
 unreadChatCount = 0;
 renderedChatIds.clear();
 $('chatMessages').innerHTML = '<div class="chat-empty">ส่งข้อความหรือรูปภาพคุยกับเพื่อนได้ทันที</div>';
 $('centerChatPopup').classList.add('hidden');
 updateUnreadBadge();
}

function appendChatMessage(msg){
 if(renderedChatIds.has(msg.id)) return;
 renderedChatIds.add(msg.id);

 const box = $('chatMessages');
 const emptyEl = box.querySelector('.chat-empty');
 if(emptyEl) emptyEl.remove();

 const isMe = (msg.senderId === playerId);
 const wrap = document.createElement('div');
 wrap.className = 'chat-msg ' + (isMe ? 'me' : 'other');

 const senderEl = document.createElement('div');
 senderEl.className = 'chat-sender';
 senderEl.textContent = isMe ? 'คุณ' : (msg.senderName || 'เพื่อนในห้อง');

 const bubble = document.createElement('div');
 bubble.className = 'chat-bubble';

 if(msg.text){
  const txtDiv = document.createElement('div');
  txtDiv.textContent = msg.text;
  bubble.appendChild(txtDiv);
 }

 if(msg.image){
  const img = document.createElement('img');
  img.className = 'chat-img';
  img.src = msg.image;
  img.alt = 'รูปภาพที่ส่ง';
  img.onclick = () => {
   $('imgLightboxSrc').src = msg.image;
   $('imgLightbox').classList.remove('hidden');
  };
  bubble.appendChild(img);
 }

 const timeEl = document.createElement('div');
 timeEl.className = 'chat-time';
 timeEl.textContent = msg.time || '';
 bubble.appendChild(timeEl);

 wrap.appendChild(senderEl);
 wrap.appendChild(bubble);
 box.appendChild(wrap);
 box.scrollTop = box.scrollHeight;

 if(!isMe && !chatOpen){
  unreadChatCount++;
  updateUnreadBadge();
  showCenterChatPopup(msg.senderName || 'เพื่อนในห้อง', msg.text || (msg.image ? 'ส่งรูปภาพมาให้ดู' : ''), msg.image || null);
  playChatNotifySFX();
 }
}

async function sendChatPayload(text = '', imageDataUrl = null){
 if(!roomCode) return;
 const cleanText = text.trim();
 if(!cleanText && !imageDataUrl) return;
 const senderName = currentUser ? currentUser.display_name : (myRole === 0 ? 'ผู้เล่น 1' : 'ผู้เล่น 2');
 try {
  const res = await api('/api/chat_send', {
   code: roomCode,
   senderId: playerId,
   senderName,
   text: cleanText,
   image: imageDataUrl
  });
  if(res.ok && res.msg){
   lastChatId = Math.max(lastChatId, res.msg.id);
   appendChatMessage(res.msg);
  }
 } catch(e){}
}

function compressAndSendImage(file){
 if(!file || !file.type.startsWith('image/')) return;
 const reader = new FileReader();
 reader.onload = ev => {
  const img = new Image();
  img.onload = () => {
   const maxDim = 760;
   let w = img.width, h = img.height;
   if(w > maxDim || h > maxDim){
    if(w > h){ h = Math.round(h * maxDim / w); w = maxDim; }
    else { w = Math.round(w * maxDim / h); h = maxDim; }
   }
   const off = document.createElement('canvas');
   off.width = w; off.height = h;
   const octx = off.getContext('2d');
   octx.drawImage(img, 0, 0, w, h);
   const dataUrl = off.toDataURL('image/jpeg', 0.72);
   sendChatPayload($('chatTextInput').value, dataUrl);
   $('chatTextInput').value = '';
  };
  img.src = ev.target.result;
 };
 reader.readAsDataURL(file);
}

const handleInScreenChatClick = () => {
 ensureAudio();
 setChatOpen(!chatOpen);
};
$('btnChatInSnooker').onclick = handleInScreenChatClick;
$('btnChatInBoard').onclick = handleInScreenChatClick;

$('chatCloseBtn').onclick = () => setChatOpen(false);
$('btnCloseCenterPopup').onclick = () => $('centerChatPopup').classList.add('hidden');
$('centerPopupReplyBtn').onclick = () => {
 ensureAudio();
 const replyVal = $('centerPopupReplyInput').value.trim();
 if(!replyVal){
  setChatOpen(true);
  return;
 }
 $('centerPopupReplyInput').value = '';
 $('centerChatPopup').classList.add('hidden');
 sendChatPayload(replyVal, null);
};
$('centerPopupReplyInput').addEventListener('keydown', e => {
 if(e.key === 'Enter'){
  e.preventDefault();
  $('centerPopupReplyBtn').click();
 }
});
$('imgLightbox').onclick = () => $('imgLightbox').classList.add('hidden');

$('chatSendBtn').onclick = () => {
 ensureAudio();
 const val = $('chatTextInput').value;
 if(!val.trim()) return;
 $('chatTextInput').value = '';
 sendChatPayload(val, null);
};
$('chatTextInput').addEventListener('keydown', e => {
 if(e.key === 'Enter'){
  e.preventDefault();
  $('chatSendBtn').click();
 }
});
$('chatPickImgBtn').onclick = () => {
 ensureAudio();
 $('chatImageInput').click();
};
$('chatImageInput').addEventListener('change', e => {
 const f = e.target.files && e.target.files[0];
 if(f) compressAndSendImage(f);
 e.target.value = '';
});
document.querySelectorAll('.chat-quick-chip').forEach(btn => {
 btn.onclick = () => {
  ensureAudio();
  sendChatPayload(btn.dataset.q || btn.textContent, null);
 };
});

function ensureAudio(){
 if(!sound) return null;
 try{
  if(!audioCtx){
   audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  }
  if(audioCtx.state === 'suspended'){
   audioCtx.resume();
  }
  if(!noiseBuffer){
   const len = Math.floor(audioCtx.sampleRate * 1.0);
   noiseBuffer = audioCtx.createBuffer(1, len, audioCtx.sampleRate);
   const data = noiseBuffer.getChannelData(0);
   for(let i = 0; i < len; i++){
    data[i] = Math.random() * 2 - 1;
   }
  }
  return audioCtx;
 }catch(e){ return null; }
}

function playBoardMoveSFX(isCapture = false, isPromo = false, isWin = false){
 const ctxA = ensureAudio();
 if(!ctxA) return;
 const now = ctxA.currentTime;

 const osc = ctxA.createOscillator();
 osc.type = isCapture ? 'sawtooth' : 'triangle';
 osc.frequency.setValueAtTime(isCapture ? 240 : 165, now);
 osc.frequency.exponentialRampToValueAtTime(isCapture ? 46 : 58, now + (isCapture ? 0.11 : 0.08));
 const gain = ctxA.createGain();
 gain.gain.setValueAtTime(isCapture ? 0.65 : 0.52, now);
 gain.gain.exponentialRampToValueAtTime(0.002, now + (isCapture ? 0.12 : 0.085));
 osc.connect(gain);
 gain.connect(ctxA.destination);
 osc.start(now);
 osc.stop(now + 0.13);

 const slideSrc = ctxA.createBufferSource();
 slideSrc.buffer = noiseBuffer;
 const bp = ctxA.createBiquadFilter();
 bp.type = 'bandpass';
 bp.frequency.setValueAtTime(isCapture ? 1500 : 950, now);
 bp.Q.setValueAtTime(3.2, now);
 const sGain = ctxA.createGain();
 sGain.gain.setValueAtTime(0.28, now);
 sGain.gain.exponentialRampToValueAtTime(0.002, now + 0.075);
 slideSrc.connect(bp);
 bp.connect(sGain);
 sGain.connect(ctxA.destination);
 slideSrc.start(now);
 slideSrc.stop(now + 0.08);

 if(isPromo || isWin){
  const notes = isWin ? [523.25, 659.25, 783.99, 1046.5] : [587.33, 880];
  notes.forEach((freq, idx) => {
   const ch = ctxA.createOscillator();
   ch.type = 'sine';
   ch.frequency.setValueAtTime(freq, now + 0.08 + idx * 0.09);
   const cg = ctxA.createGain();
   cg.gain.setValueAtTime(0.28, now + 0.08 + idx * 0.09);
   cg.gain.exponentialRampToValueAtTime(0.002, now + 0.24 + idx * 0.09);
   ch.connect(cg);
   cg.connect(ctxA.destination);
   ch.start(now + 0.08 + idx * 0.09);
   ch.stop(now + 0.25 + idx * 0.09);
  });
 }
}

function playChalkSFX(){
 const ctxA = ensureAudio();
 if(!ctxA) return;
 const now = ctxA.currentTime;
 [0, 0.09, 0.18].forEach((offset, idx) => {
  const src = ctxA.createBufferSource();
  src.buffer = noiseBuffer;
  const filter = ctxA.createBiquadFilter();
  filter.type = 'bandpass';
  filter.frequency.setValueAtTime(2400 + idx * 350, now + offset);
  filter.Q.setValueAtTime(4.5, now + offset);

  const gain = ctxA.createGain();
  gain.gain.setValueAtTime(0.001, now + offset);
  gain.gain.linearRampToValueAtTime(0.42, now + offset + 0.015);
  gain.gain.exponentialRampToValueAtTime(0.005, now + offset + 0.075);

  src.connect(filter);
  filter.connect(gain);
  gain.connect(ctxA.destination);
  src.start(now + offset);
  src.stop(now + offset + 0.08);
 });
}

function playCueStrikeSFX(pwrRatio = 0.7){
 const ctxA = ensureAudio();
 if(!ctxA) return;
 const now = ctxA.currentTime;
 const vol = Math.min(0.95, 0.45 + pwrRatio * 0.5);

 const osc = ctxA.createOscillator();
 osc.type = 'triangle';
 osc.frequency.setValueAtTime(260 + pwrRatio * 120, now);
 osc.frequency.exponentialRampToValueAtTime(55, now + 0.09);

 const gain = ctxA.createGain();
 gain.gain.setValueAtTime(vol, now);
 gain.gain.exponentialRampToValueAtTime(0.002, now + 0.095);

 osc.connect(gain);
 gain.connect(ctxA.destination);
 osc.start(now);
 osc.stop(now + 0.1);

 const snap = ctxA.createBufferSource();
 snap.buffer = noiseBuffer;
 const hp = ctxA.createBiquadFilter();
 hp.type = 'highpass';
 hp.frequency.setValueAtTime(1100, now);
 const snapGain = ctxA.createGain();
 snapGain.gain.setValueAtTime(vol * 0.65, now);
 snapGain.gain.exponentialRampToValueAtTime(0.002, now + 0.035);
 snap.connect(hp);
 hp.connect(snapGain);
 snapGain.connect(ctxA.destination);
 snap.start(now);
 snap.stop(now + 0.04);
}

function playBallHitSFX(intensity = 0.7){
 const ctxA = ensureAudio();
 if(!ctxA) return;
 const now = ctxA.currentTime;
 const vol = Math.min(0.85, Math.max(0.22, intensity * 0.85));

 const osc = ctxA.createOscillator();
 osc.type = 'sine';
 osc.frequency.setValueAtTime(920 + intensity * 380, now);
 osc.frequency.exponentialRampToValueAtTime(220, now + 0.045);

 const gain = ctxA.createGain();
 gain.gain.setValueAtTime(vol, now);
 gain.gain.exponentialRampToValueAtTime(0.002, now + 0.05);

 osc.connect(gain);
 gain.connect(ctxA.destination);
 osc.start(now);
 osc.stop(now + 0.055);
}

function playRailHitSFX(intensity = 0.5){
 const ctxA = ensureAudio();
 if(!ctxA) return;
 const now = ctxA.currentTime;
 const vol = Math.min(0.65, Math.max(0.18, intensity * 0.65));

 const osc = ctxA.createOscillator();
 osc.type = 'triangle';
 osc.frequency.setValueAtTime(175, now);
 osc.frequency.exponentialRampToValueAtTime(48, now + 0.07);

 const gain = ctxA.createGain();
 gain.gain.setValueAtTime(vol, now);
 gain.gain.exponentialRampToValueAtTime(0.002, now + 0.075);

 osc.connect(gain);
 gain.connect(ctxA.destination);
 osc.start(now);
 osc.stop(now + 0.08);
}

function playPocketDropSFX(){
 const ctxA = ensureAudio();
 if(!ctxA) return;
 const now = ctxA.currentTime;

 const sub = ctxA.createOscillator();
 sub.type = 'sine';
 sub.frequency.setValueAtTime(140, now);
 sub.frequency.exponentialRampToValueAtTime(34, now + 0.24);

 const subGain = ctxA.createGain();
 subGain.gain.setValueAtTime(0.95, now);
 subGain.gain.exponentialRampToValueAtTime(0.002, now + 0.25);

 sub.connect(subGain);
 subGain.connect(ctxA.destination);
 sub.start(now);
 sub.stop(now + 0.26);

 const rollNoise = ctxA.createBufferSource();
 rollNoise.buffer = noiseBuffer;
 const lp = ctxA.createBiquadFilter();
 lp.type = 'lowpass';
 lp.frequency.setValueAtTime(520, now + 0.03);
 const rGain = ctxA.createGain();
 rGain.gain.setValueAtTime(0.55, now + 0.03);
 rGain.gain.exponentialRampToValueAtTime(0.002, now + 0.28);
 rollNoise.connect(lp);
 lp.connect(rGain);
 rGain.connect(ctxA.destination);
 rollNoise.start(now + 0.03);
 rollNoise.stop(now + 0.29);
}

const CHESS_PIECE_NAMES = {
 P: 'เบี้ย', R: 'เรือ', N: 'ม้า', B: 'บิชอป', Q: 'ควีน', K: 'คิง'
};

function getChessSVG(code){
 const isWhite = code[0] === 'w';
 const type = code[1];
 const fill1 = isWhite ? '#fffdf5' : '#3d434d';
 const fill2 = isWhite ? '#d5c4a3' : '#121418';
 const stroke = isWhite ? '#523d21' : '#aab4c4';
 const detail = isWhite ? '#785a32' : '#d0d8e4';
 const gradId = 'cg_' + code + '_' + Math.random().toString(36).slice(2, 6);

 const shapes = {
  P: '<path d="M22 13.5a5.5 5.5 0 1 1-5.5 5.5A5.5 5.5 0 0 1 22 13.5zm-6.5 13h13l-2.2 6.5h-8.6zm-3.5 9h20l2 4H10z"/>',
  R: '<path d="M12 10h4v4h4v-4h4v4h4v-4h4v7l-3 3v12l3 3v5H12v-5l3-3V20l-3-3z"/>',
  N: '<path d="M14 38h18l-1.5-4H15.5zm2-6h13l-1-9c2.5-1.5 4.5-4.5 3.5-8.5-.8-3.2-4-5.5-7.5-5.5l-2-2.5-2 3c-3.5 1-6 4.2-6 8.5 0 2.5 1.5 4.2 3.5 4.5l1.5-.8c1.2-.6 2.5.2 2.2 1.5L16 32z"/>',
  B: '<path d="M22 8a2.5 2.5 0 1 1-2.5 2.5A2.5 2.5 0 0 1 22 8zm0 5.5c4.5 3.5 7 8 5.5 13.5h-11C15 21.5 17.5 17 22 13.5zm-7.5 16h15l-1.5 4h-12zm-2.5 6h20l1.5 4.5h-23z"/>',
  Q: '<path d="M10 15l4 13h16l4-13-6 6-6-9-6 9zm3.5 15h17l-1.5 4h-14zm-2 6h21l1.5 4h-24z"/><circle cx="10" cy="13" r="2"/><circle cx="22" cy="10" r="2.2"/><circle cx="34" cy="13" r="2"/>',
  K: '<path d="M20.5 6h3v3.5H27v3h-3.5V16h-3v-3.5H17v-3h3.5zm-7.5 11c3-2.5 6.5-2.5 9 0 2.5-2.5 6-2.5 9 0l-2.5 12h-13zm1.5 14h15l-1.5 4h-12zm-2.5 6h20l1.5 4h-23z"/>'
 };

 return '<svg viewBox="0 0 44 44" xmlns="http://www.w3.org/2000/svg">' +
  '<defs><linearGradient id="' + gradId + '" x1="0%" y1="0%" x2="100%" y2="100%">' +
  '<stop offset="0%" stop-color="' + fill1 + '"/><stop offset="100%" stop-color="' + fill2 + '"/>' +
  '</linearGradient></defs>' +
  '<g fill="url(#' + gradId + ')" stroke="' + stroke + '" stroke-width="1.9" stroke-linejoin="round">' +
  (shapes[type] || '') + '</g>' +
  '<line x1="13" y1="35" x2="31" y2="35" stroke="' + detail + '" stroke-width="1.5" stroke-linecap="round"/></svg>';
}

function inBounds(r, c){ return r >= 0 && r < 8 && c >= 0 && c < 8; }

function isSquareAttackedBy(board, targetR, targetC, attackerSide){
 for(let r = 0; r < 8; r++){
  for(let c = 0; c < 8; c++){
   const p = board[r][c];
   if(!p || p[0] !== attackerSide) continue;
   const type = p[1];
   if(type === 'P'){
    const dir = attackerSide === 'w' ? -1 : 1;
    if(r + dir === targetR && Math.abs(c - targetC) === 1) return true;
   } else if(type === 'N'){
    const dr = Math.abs(r - targetR), dc = Math.abs(c - targetC);
    if((dr === 2 && dc === 1) || (dr === 1 && dc === 2)) return true;
   } else if(type === 'K'){
    if(Math.abs(r - targetR) <= 1 && Math.abs(c - targetC) <= 1) return true;
   } else {
    const dirs = [];
    if(type === 'R' || type === 'Q') dirs.push([-1,0],[1,0],[0,-1],[0,1]);
    if(type === 'B' || type === 'Q') dirs.push([-1,-1],[-1,1],[1,-1],[1,1]);
    for(const [dr, dc] of dirs){
     let nr = r + dr, nc = c + dc;
     while(inBounds(nr, nc)){
      if(nr === targetR && nc === targetC) return true;
      if(board[nr][nc]) break;
      nr += dr; nc += dc;
     }
    }
   }
  }
 }
 return false;
}

function isKingInCheck(board, side){
 const opp = side === 'w' ? 'b' : 'w';
 for(let r = 0; r < 8; r++){
  for(let c = 0; c < 8; c++){
   if(board[r][c] === side + 'K'){
    return isSquareAttackedBy(board, r, c, opp);
   }
  }
 }
 return false;
}

function getPseudoChessMoves(board, r, c){
 const p = board[r][c];
 if(!p) return [];
 const side = p[0];
 const type = p[1];
 const opp = side === 'w' ? 'b' : 'w';
 const moves = [];

 function addStep(tr, tc){
  if(!inBounds(tr, tc)) return false;
  const target = board[tr][tc];
  if(!target){
   moves.push({toR: tr, toC: tc, caps: []});
   return true;
  }
  if(target[0] === opp){
   moves.push({toR: tr, toC: tc, caps: [[tr, tc]]});
  }
  return false;
 }

 if(type === 'P'){
  const dir = side === 'w' ? -1 : 1;
  const startRow = side === 'w' ? 6 : 1;
  const promoRow = side === 'w' ? 0 : 7;
  if(inBounds(r + dir, c) && !board[r + dir][c]){
   moves.push({toR: r + dir, toC: c, caps: [], promo: (r + dir === promoRow)});
   if(r === startRow && !board[r + dir * 2][c]){
    moves.push({toR: r + dir * 2, toC: c, caps: [], promo: false});
   }
  }
  for(const dc of [-1, 1]){
   const nr = r + dir, nc = c + dc;
   if(inBounds(nr, nc) && board[nr][nc] && board[nr][nc][0] === opp){
    moves.push({toR: nr, toC: nc, caps: [[nr, nc]], promo: (nr === promoRow)});
   }
  }
 } else if(type === 'N'){
  for(const [dr, dc] of [[-2,-1],[-2,1],[-1,-2],[-1,2],[1,-2],[1,2],[2,-1],[2,1]]){
   addStep(r + dr, c + dc);
  }
 } else if(type === 'K'){
  for(let dr = -1; dr <= 1; dr++){
   for(let dc = -1; dc <= 1; dc++){
    if(dr !== 0 || dc !== 0) addStep(r + dr, c + dc);
   }
  }
 } else {
  const dirs = [];
  if(type === 'R' || type === 'Q') dirs.push([-1,0],[1,0],[0,-1],[0,1]);
  if(type === 'B' || type === 'Q') dirs.push([-1,-1],[-1,1],[1,-1],[1,1]);
  for(const [dr, dc] of dirs){
   let nr = r + dr, nc = c + dc;
   while(addStep(nr, nc)){
    nr += dr; nc += dc;
   }
  }
 }
 return moves;
}

function getChessMoves(board, r, c){
 const p = board[r][c];
 if(!p) return [];
 const side = p[0];
 const raw = getPseudoChessMoves(board, r, c);
 return raw.filter(m => {
  const sim = board.map(row => row.slice());
  sim[r][c] = '';
  for(const [cr, cc] of (m.caps || [])) sim[cr][cc] = '';
  sim[m.toR][m.toC] = m.promo ? (side + 'Q') : p;
  return !isKingInCheck(sim, side);
 });
}

function getCheckersPieceMoves(board, r, c, onlyCaptures = false){
 const p = board[r][c];
 if(!p) return [];
 const side = p[0];
 const isKing = p[1] === 'K';
 const opp = side === 'w' ? 'b' : 'w';
 const promoRow = side === 'w' ? 0 : 7;
 const dirs = isKing ? [[-1,-1],[-1,1],[1,-1],[1,1]] : (side === 'w' ? [[-1,-1],[-1,1]] : [[1,-1],[1,1]]);

 const capMoves = [];
 const stepMoves = [];

 if(!isKing){
  for(const [dr, dc] of dirs){
   const mr = r + dr, mc = c + dc;
   const jr = r + dr * 2, jc = c + dc * 2;
   if(inBounds(jr, jc) && board[mr][mc] && board[mr][mc][0] === opp && !board[jr][jc]){
    capMoves.push({toR: jr, toC: jc, caps: [[mr, mc]], promo: (jr === promoRow)});
   } else if(!onlyCaptures && inBounds(mr, mc) && !board[mr][mc]){
    stepMoves.push({toR: mr, toC: mc, caps: [], promo: (mr === promoRow)});
   }
  }
 } else {
  for(const [dr, dc] of dirs){
   let nr = r + dr, nc = c + dc;
   let metOpp = null;
   while(inBounds(nr, nc)){
    const cell = board[nr][nc];
    if(!cell){
     if(metOpp){
      capMoves.push({toR: nr, toC: nc, caps: [metOpp], promo: false});
     } else if(!onlyCaptures){
      stepMoves.push({toR: nr, toC: nc, caps: [], promo: false});
     }
    } else if(cell[0] === opp && !metOpp){
     metOpp = [nr, nc];
    } else {
     break;
    }
    nr += dr; nc += dc;
   }
  }
 }
 return capMoves.length ? capMoves : (onlyCaptures ? [] : stepMoves);
}

function sideHasAnyCheckersCapture(board, side){
 for(let r = 0; r < 8; r++){
  for(let c = 0; c < 8; c++){
   if(board[r][c] && board[r][c][0] === side){
    const m = getCheckersPieceMoves(board, r, c, true);
    if(m.length > 0) return true;
   }
  }
 }
 return false;
}

function getValidMovesForCell(r, c){
 const p = boardState[r] && boardState[r][c];
 if(!p) return [];
 const side = boardTurn === 0 ? 'w' : 'b';
 if(p[0] !== side) return [];

 if(roomGameType === 'chess'){
  return getChessMoves(boardState, r, c);
 } else {
  if(boardMustContinue && (boardMustContinue.r !== r || boardMustContinue.c !== c)){
   return [];
  }
  const mustCap = !!boardMustContinue || sideHasAnyCheckersCapture(boardState, side);
  return getCheckersPieceMoves(boardState, r, c, mustCap);
 }
}

function renderBoardUI(){
 const grid = $('boardGrid');
 if(!grid || !boardState.length) return;
 grid.innerHTML = '';

 if(roomGameType === 'chess'){
  $('boardGameBadge').textContent = '♟️ หมากรุกสากล (FIDE Rules)';
  $('boardRuleHint').textContent = 'กติกามาตรฐานสากล: เดินสลับตา • กด "หยุดเกม" เพื่อรับเงินจากคะแนนที่ทำได้ • หากกดออกจากห้อง คะแนนรอบนี้จะหายฟรี!';
 } else {
  $('boardGameBadge').textContent = '🔴 หมากฮอส (International Draughts)';
  $('boardRuleHint').textContent = 'กติกามาตรฐานสากล: บังคับกินเมื่อมีตัวกินและกินต่อเนื่องได้ • กด "หยุดเกม" เพื่อรับเงิน • ออกจากห้องคะแนนหายฟรี!';
 }

 const ranks = boardFlip ? [7,6,5,4,3,2,1,0] : [0,1,2,3,4,5,6,7];
 const files = boardFlip ? [7,6,5,4,3,2,1,0] : [0,1,2,3,4,5,6,7];
 const fileChars = ['a','b','c','d','e','f','g','h'];

 for(let ri = 0; ri < 8; ri++){
  for(let ci = 0; ci < 8; ci++){
   const r = ranks[ri];
   const c = files[ci];
   const sq = document.createElement('div');
   const isLight = (r + c) % 2 === 0;
   sq.className = 'sq ' + (isLight ? 'light' : 'dark');

   if(boardSelected && boardSelected.r === r && boardSelected.c === c){
    sq.classList.add('selected');
   }
   if(boardLastMove){
    if(boardLastMove.from[0] === r && boardLastMove.from[1] === c) sq.classList.add('last-from');
    if(boardLastMove.to[0] === r && boardLastMove.to[1] === c) sq.classList.add('last-to');
   }

   const mv = boardValidMoves.find(m => m.toR === r && m.toC === c);
   if(mv){
    sq.classList.add(mv.caps && mv.caps.length ? 'valid-capture' : 'valid-move');
   }

   if(ci === 0){
    const rk = document.createElement('span');
    rk.className = 'sq-coord-rank';
    rk.textContent = String(8 - r);
    sq.appendChild(rk);
   }
   if(ri === 7){
    const fl = document.createElement('span');
    fl.className = 'sq-coord-file';
    fl.textContent = fileChars[c];
    sq.appendChild(fl);
   }

   const piece = boardState[r][c];
   if(piece){
    if(roomGameType === 'chess'){
     const wrap = document.createElement('div');
     wrap.className = 'chess-piece';
     wrap.innerHTML = getChessSVG(piece);
     sq.appendChild(wrap);
    } else {
     const disc = document.createElement('div');
     disc.className = 'checker-disc ' + (piece[0] === 'w' ? 'white' : 'black');
     if(piece[1] === 'K'){
      const cr = document.createElement('span');
      cr.className = 'checker-king-crown';
      cr.textContent = '👑';
      disc.appendChild(cr);
     }
     sq.appendChild(disc);
    }
   }

   sq.onclick = () => onBoardSquareClick(r, c);
   grid.appendChild(sq);
  }
 }

 const name1 = playerNames[0] || 'ผู้เล่น 1';
 const name2 = gameMode === 'ai' ? 'AI' : (playerNames[1] || 'ผู้เล่น 2');
 $('boardP1Name').textContent = (myRole === 0 ? name1 + ' (คุณ • ขาว)' : name1 + ' (ฝ่ายขาว)');
 $('boardP2Name').textContent = (myRole === 1 ? name2 + ' (คุณ • ดำ)' : name2 + ' (ฝ่ายดำ)');
 $('boardScore1').textContent = boardCaptured[0].length;
 $('boardScore2').textContent = boardCaptured[1].length;

 $('boardCardP1').classList.toggle('active-turn', boardTurn === 0 && boardWinner === null);
 $('boardCardP2').classList.toggle('active-turn', boardTurn === 1 && boardWinner === null);

 const turnEl = $('boardTurn');
 if(boardWinner !== null){
  const winName = boardWinner === 0 ? name1 : name2;
  turnEl.textContent = '🏆 ' + winName + ' จบเกม!';
  turnEl.style.borderColor = '#4cd192';
 } else {
  const myT = isMyBoardTurn();
  turnEl.textContent = myT ? 'ตาของคุณ! (เลือกเดินหมาก)' : (gameMode === 'ai' ? 'ตาของ AI กำลังคิด...' : 'รอ ' + (boardTurn === 0 ? name1 : name2) + '...');
  turnEl.style.borderColor = myT ? '#e2bd68' : '#3c4f46';
 }

 const fmtCap = arr => arr.length ? arr.map(x => roomGameType === 'chess' ? (CHESS_PIECE_NAMES[x[1]] || x) : (x[1]==='K'?'ฮอส':'เบี้ย')).join(', ') : '-';
 $('capByWhite').textContent = fmtCap(boardCaptured[0]);
 $('capByBlack').textContent = fmtCap(boardCaptured[1]);
}

async function onBoardSquareClick(r, c){
 ensureAudio();
 if(!isMyBoardTurn()) return;

 const side = boardTurn === 0 ? 'w' : 'b';
 const clickedMove = boardValidMoves.find(m => m.toR === r && m.toC === c);

 if(clickedMove && boardSelected){
  await executeBoardMove(boardSelected.r, boardSelected.c, clickedMove, false);
  return;
 }

 const cell = boardState[r][c];
 if(cell && cell[0] === side){
  if(boardMustContinue && (boardMustContinue.r !== r || boardMustContinue.c !== c)){
   sayBoard('ต้องใช้หมากตัวเดิมกินต่อให้จบ!');
   return;
  }
  boardSelected = {r, c};
  boardValidMoves = getValidMovesForCell(r, c);
  renderBoardUI();
 } else {
  if(!boardMustContinue){
   boardSelected = null;
   boardValidMoves = [];
   renderBoardUI();
  }
 }
}

async function executeBoardMove(fromR, fromC, moveObj, isAiMove = false){
 const piece = boardState[fromR][fromC];
 if(!piece) return;
 const moverSide = boardTurn;
 const isCapture = moveObj.caps && moveObj.caps.length > 0;

 boardState[fromR][fromC] = '';
 if(isCapture){
  for(const [cr, cc] of moveObj.caps){
   const capPiece = boardState[cr][cc];
   if(capPiece) boardCaptured[moverSide].push(capPiece);
   boardState[cr][cc] = '';
  }
 }

 let placedPiece = piece;
 if(moveObj.promo){
  placedPiece = piece[0] + (roomGameType === 'chess' ? 'Q' : 'K');
 }
 boardState[moveObj.toR][moveObj.toC] = placedPiece;
 boardLastMove = {from: [fromR, fromC], to: [moveObj.toR, moveObj.toC]};

 let canJumpAgain = false;
 if(roomGameType === 'checkers' && isCapture && !moveObj.promo){
  const moreCaps = getCheckersPieceMoves(boardState, moveObj.toR, moveObj.toC, true);
  if(moreCaps.length > 0){
   canJumpAgain = true;
   boardMustContinue = {r: moveObj.toR, c: moveObj.toC};
   boardSelected = {r: moveObj.toR, c: moveObj.toC};
   boardValidMoves = moreCaps;
  }
 }

 if(!canJumpAgain){
  boardMustContinue = null;
  boardSelected = null;
  boardValidMoves = [];
  boardTurn = 1 - boardTurn;
 }

 let msgText = canJumpAgain ? 'กินได้อีก! ต้องเดินกินต่อทันที' : (boardTurn === 0 ? 'ตาของฝ่ายขาว' : 'ตาของฝ่ายดำ');
 let wonNow = false;
 if(roomGameType === 'chess'){
  const oppKing = (moverSide === 0 ? 'bK' : 'wK');
  const kingAlive = boardState.some(row => row.includes(oppKing));
  const nextSide = boardTurn === 0 ? 'w' : 'b';
  let nextHasMove = false;
  for(let rr = 0; rr < 8 && !nextHasMove; rr++){
   for(let cc = 0; cc < 8 && !nextHasMove; cc++){
    if(boardState[rr][cc] && boardState[rr][cc][0] === nextSide){
     if(getChessMoves(boardState, rr, cc).length > 0) nextHasMove = true;
    }
   }
  }
  const wName = moverSide === 0 ? (playerNames[0] || 'ฝ่ายขาว') : (gameMode === 'ai' ? 'AI' : (playerNames[1] || 'ฝ่ายดำ'));
  if(!kingAlive){
   boardWinner = moverSide;
   wonNow = true;
   msgText = '🏆 จบเกม! ' + wName + ' กินคิงและชนะ!';
  } else if(!nextHasMove){
   const inChk = isKingInCheck(boardState, nextSide);
   if(inChk){
    boardWinner = moverSide;
    wonNow = true;
    msgText = '🏆 รุกฆาต (Checkmate)! ' + wName + ' เป็นผู้ชนะตามกติกามาตรฐานสากล!';
   } else {
    msgText = '🤝 เสมอกันตามกติกา (Stalemate)! ไม่มีตาเดินถูกกติกา';
   }
  } else if(isKingInCheck(boardState, nextSide)){
   msgText = '⚠️ รุกคิง! ' + (nextSide === 'w' ? 'ฝ่ายขาว' : 'ฝ่ายดำ') + ' ต้องแก้รุก';
  }
 } else {
  const nextSide = boardTurn === 0 ? 'w' : 'b';
  let hasPiece = false, hasMove = false;
  for(let rr = 0; rr < 8; rr++){
   for(let cc = 0; cc < 8; cc++){
    if(boardState[rr][cc] && boardState[rr][cc][0] === nextSide){
     hasPiece = true;
     const mvs = getCheckersPieceMoves(boardState, rr, cc, false);
     if(mvs.length > 0) hasMove = true;
    }
   }
  }
  if(!hasPiece || !hasMove){
   boardWinner = moverSide;
   wonNow = true;
   const wName = moverSide === 0 ? (playerNames[0] || 'ฝ่ายขาว') : (gameMode === 'ai' ? 'AI' : (playerNames[1] || 'ฝ่ายดำ'));
   msgText = '🏆 จบเกม! ' + wName + ' เป็นฝ่ายชนะ!';
  }
 }

 playBoardMoveSFX(isCapture, !!moveObj.promo, wonNow);
 sayBoard(msgText);
 renderBoardUI();

 if(roomCode){
  stateVersion++;
  await api('/api/board/move', {
   code: roomCode,
   playerId,
   version: stateVersion,
   board: boardState,
   boardTurn,
   boardLastMove,
   boardCaptured,
   boardWinner,
   boardMustContinue,
   message: msgText
  });
 }

 if(gameMode === 'ai' && boardTurn === 1 && boardWinner === null){
  clearTimeout(aiTimeout);
  aiTimeout = setTimeout(aiBoardPlay, 520);
 } else if(proAutoEnabled && isMyBoardTurn() && boardWinner === null){
  scheduleProAutoTick(320);
 }
}

function aiBoardPlay(){
 if(gameMode !== 'ai' || boardTurn !== 1 || boardWinner !== null) return;
 const allMoves = [];
 const mustCap = !!boardMustContinue || (roomGameType === 'checkers' && sideHasAnyCheckersCapture(boardState, 'b'));

 for(let r = 0; r < 8; r++){
  for(let c = 0; c < 8; c++){
   if(boardMustContinue && (boardMustContinue.r !== r || boardMustContinue.c !== c)) continue;
   const p = boardState[r][c];
   if(p && p[0] === 'b'){
    const mvs = roomGameType === 'chess'
     ? getChessMoves(boardState, r, c)
     : getCheckersPieceMoves(boardState, r, c, mustCap);
    for(const m of mvs){
     allMoves.push({fromR: r, fromC: c, move: m});
    }
   }
  }
 }
 if(!allMoves.length){
  boardWinner = 0;
  sayBoard('🏆 AI ไม่มีตาเดินแล้ว คุณชนะ!');
  renderBoardUI();
  return;
 }

 const pieceVal = {P: 10, N: 32, B: 33, R: 50, Q: 90, K: 900, M: 20};
 let bestScore = -9999;
 let bestChoices = [];
 for(const item of allMoves){
  let sc = Math.random() * 6;
  if(item.move.caps && item.move.caps.length){
   for(const [cr, cc] of item.move.caps){
    const cp = boardState[cr][cc];
    sc += (cp ? (pieceVal[cp[1]] || 25) : 25) * 2;
   }
  }
  if(item.move.promo) sc += 40;
  if(sc > bestScore){
   bestScore = sc;
   bestChoices = [item];
  } else if(Math.abs(sc - bestScore) < 3){
   bestChoices.push(item);
  }
 }
 const chosen = bestChoices[Math.floor(Math.random() * bestChoices.length)];
 executeBoardMove(chosen.fromR, chosen.fromC, chosen.move, true);
}

const boardStageEl = $('boardStageWrap');
const btnBoardFs = $('btnBoardFullscreen');

function setBoardFullscreenUI(active){
 isBoardExpanded = active;
 boardStageEl.classList.toggle('is-fullscreen', active);
 btnBoardFs.innerHTML = active ? '✕ ย่อหน้าจอ' : '⛶ ขยายเต็มจอ';
 document.body.style.overflow = active ? 'hidden' : '';
}

btnBoardFs.onclick = async () => {
 ensureAudio();
 if(!isBoardExpanded){
  setBoardFullscreenUI(true);
  try {
   if(boardStageEl.requestFullscreen) await boardStageEl.requestFullscreen();
   else if(boardStageEl.webkitRequestFullscreen) await boardStageEl.webkitRequestFullscreen();
  } catch(e){}
 } else {
  setBoardFullscreenUI(false);
  try {
   if(document.fullscreenElement) await document.exitFullscreen();
   else if(document.webkitExitFullscreen) await document.webkitExitFullscreen();
  } catch(e){}
 }
};

$('btnBoardReset').onclick = async () => {
 if(!roomCode) return;
 matchSettled = false;
 const res = await api('/api/board/reset', {code: roomCode, playerId});
 if(res.ok){
  applyServerState(res.room);
  if(proAutoEnabled) scheduleProAutoTick(350);
 }
};
$('btnBoardFlip').onclick = () => {
 boardFlip = !boardFlip;
 renderBoardUI();
};
$('btnBoardSound').onclick = () => {
 sound = !sound;
 const label = 'เสียง: ' + (sound ? 'เปิด' : 'ปิด');
 $('sound').textContent = label;
 $('btnBoardSound').textContent = label;
 if(sound) ensureAudio();
};
$('btnBoardLeave').onclick = () => leaveRoom(false);

function setPowerValue(val){
 power = Math.max(10, Math.min(100, Math.round(val)));
 $('power').value = power;
 $('pullPowerVal').textContent = power + '%';
 $('aimPowerHudVal').textContent = power + '%';
}

const pullPad = $('pullPowerPad');
let pullDragState = null;

pullPad.addEventListener('pointerdown', e => {
 ensureAudio();
 if(!isMyTurnNow() || moving) return;
 pullDragState = {
  startX: e.clientX,
  startY: e.clientY,
  startPower: power
 };
 pullPad.classList.add('pulling');
 pullPad.setPointerCapture(e.pointerId);
 syncAimPowerHud();
 e.preventDefault();
});

pullPad.addEventListener('pointermove', e => {
 if(!pullDragState) return;
 const forwardUpDelta = (pullDragState.startY - e.clientY) * 0.65;
 setPowerValue(pullDragState.startPower + forwardUpDelta);
});

pullPad.addEventListener('pointerup', () => {
 if(!pullDragState) return;
 pullDragState = null;
 pullPad.classList.remove('pulling');
 syncAimPowerHud();
});

pullPad.addEventListener('pointercancel', () => {
 if(!pullDragState) return;
 pullDragState = null;
 pullPad.classList.remove('pulling');
 syncAimPowerHud();
});

function getRailPointAtAngle(ang){
 const cx = table.x + table.w * 0.5;
 const cy = table.y + table.h * 0.5;
 return {
  x: cx + Math.cos(ang) * railRadiusX,
  y: cy + Math.sin(ang) * railRadiusY,
  z: railHeight
 };
}

function updateCameraStance(dt){
 const myTurn = isMyTurnNow();
 const c = cue();
 const isFreeOrbiting = (drag && drag.mode === 'orbit360') || !!globalOrbitDrag;

 if(moving || !myTurn || !c || isFreeOrbiting){
  if(stancePhase !== 'rail_spectate'){
   stancePhase = 'rail_spectate';
   stanceProgress = 0;
  }
  const railPt = getRailPointAtAngle(railOrbitAngle);
  const lerpK = isFreeOrbiting ? Math.min(1, dt * 28) : Math.min(1, dt * 4.5);
  camPos.x += (railPt.x - camPos.x) * lerpK;
  camPos.y += (railPt.y - camPos.y) * lerpK;
  camPos.z += (railPt.z - camPos.z) * lerpK;

  const focusX = table.x + table.w * 0.5;
  const focusY = table.y + table.h * 0.5;
  const targetYaw = Math.atan2(focusY - camPos.y, focusX - camPos.x);
  let diffYaw = targetYaw - camYaw;
  while(diffYaw > Math.PI) diffYaw -= Math.PI * 2;
  while(diffYaw < -Math.PI) diffYaw += Math.PI * 2;
  camYaw += diffYaw * lerpK;
  camPitch += (0.44 - camPitch) * lerpK;
  return;
 }

 if(stancePhase === 'rail_spectate'){
  stancePhase = 'walking_to_spot';
  stanceProgress = 0;
  shotStartCam = {x: camPos.x, y: camPos.y, z: camPos.z, yaw: camYaw, pitch: camPitch};
 }

 const cueApproachX = c.x - Math.cos(aimAngle) * 245;
 const cueApproachY = c.y - Math.sin(aimAngle) * 245;
 const cueLowZ = 115;

 if(stancePhase === 'walking_to_spot'){
  stanceProgress = Math.min(1, stanceProgress + dt * 2.4);
  const ease = 1 - Math.pow(1 - stanceProgress, 3);
  const start = shotStartCam || camPos;
  camPos.x = start.x + (cueApproachX - start.x) * ease;
  camPos.y = start.y + (cueApproachY - start.y) * ease;
  camPos.z = start.z + (195 - start.z) * ease;

  let diffYaw = aimAngle - camYaw;
  while(diffYaw > Math.PI) diffYaw -= Math.PI * 2;
  while(diffYaw < -Math.PI) diffYaw += Math.PI * 2;
  camYaw += diffYaw * Math.min(1, dt * 10);
  camPitch += (0.35 - camPitch) * Math.min(1, dt * 8);

  if(stanceProgress >= 1){
   stancePhase = 'bending_to_cue';
   stanceProgress = 0;
  }
 } else if(stancePhase === 'bending_to_cue'){
  stanceProgress = Math.min(1, stanceProgress + dt * 3.0);
  const ease = 1 - Math.pow(1 - stanceProgress, 2.5);
  camPos.x += (cueApproachX - camPos.x) * Math.min(1, dt * 18);
  camPos.y += (cueApproachY - camPos.y) * Math.min(1, dt * 18);
  camPos.z = 195 + (cueLowZ - 195) * ease;

  let diffYaw = aimAngle - camYaw;
  while(diffYaw > Math.PI) diffYaw -= Math.PI * 2;
  while(diffYaw < -Math.PI) diffYaw += Math.PI * 2;
  camYaw += diffYaw * Math.min(1, dt * 18);
  camPitch = 0.35 + (0.24 - 0.35) * ease;
 }
}

function updateChalkUI(){
 chalkLevel = Math.max(0, Math.min(100, chalkLevel));
 const pctTxt = Math.round(chalkLevel) + '%';
 $('chalkBar').style.width = chalkLevel + '%';
 $('chalkPct').textContent = pctTxt;
 $('fsChalkPct').textContent = pctTxt;
 if(chalkLevel < 25){
  $('chalkBar').style.background = 'linear-gradient(90deg,#d9534f,#ff8a80)';
 } else if(chalkLevel < 55){
  $('chalkBar').style.background = 'linear-gradient(90deg,#e2bd68,#ffe082)';
 } else {
  $('chalkBar').style.background = 'linear-gradient(90deg,#2c82c9,#68c9ff)';
 }
}

function triggerChalkAction(){
 ensureAudio();
 chalkLevel = 100;
 chalkAnim = 1.0;
 updateChalkUI();
 playChalkSFX();
 say('ฝนหัวไม้คิวเรียบร้อย • หัวคิวคมกริบ แทงแม่นยำ 100%');
}

$('btnChalk').onclick = triggerChalkAction;
$('fsBtnChalk').onclick = triggerChalkAction;

$('btnToggleCam').onclick = () => {
 viewMode = (viewMode === 'cue3d') ? 'top2d' : 'cue3d';
 const btn = $('btnToggleCam');
 if(viewMode === 'cue3d'){
  btn.textContent = '🎱 มุมมอง: ขอบโต๊ะ 3D';
  btn.classList.add('cue-active');
  say('มุมมองขอบโต๊ะ 3D • ลากเลื่อนดูรอบโต๊ะ 360° ได้ทุกจุดบนหน้าจอหลังยิงเสร็จ • ตอนยิงลากเล็งแล้วพุ่งตรงตามเส้นช่วยเล็ง');
 } else {
  btn.textContent = '📐 มุมมอง: มุมสูง 2D';
  btn.classList.remove('cue-active');
  say('มุมมองสูง 2D • ลากหมุนเล็งรอบทิศ 360° ได้ทันทีและแทงพุ่งตรงตามเส้นช่วยเล็ง');
 }
};

const stageEl = $('tableStage');
const btnFs = $('btnFullscreen');

function setFullscreenUI(active){
 isExpanded = active;
 stageEl.classList.toggle('is-fullscreen', active);
 btnFs.innerHTML = active ? '✕ ย่อหน้าจอ' : '⛶ ขยายเต็มจอ';
 document.body.style.overflow = active ? 'hidden' : '';
}

btnFs.onclick = async () => {
 ensureAudio();
 if(!isExpanded){
  setFullscreenUI(true);
  try {
   if(stageEl.requestFullscreen) await stageEl.requestFullscreen();
   else if(stageEl.webkitRequestFullscreen) await stageEl.webkitRequestFullscreen();
  } catch(e){}
 } else {
  setFullscreenUI(false);
  try {
   if(document.fullscreenElement) await document.exitFullscreen();
   else if(document.webkitExitFullscreen) await document.webkitExitFullscreen();
  } catch(e){}
 }
};

document.addEventListener('fullscreenchange', () => {
 if(!document.fullscreenElement){
  if(isExpanded) setFullscreenUI(false);
  if(isBoardExpanded) setBoardFullscreenUI(false);
 }
});

function showScreen(name){
 ['authScreen', 'lobbyScreen', 'waitScreen', 'gameScreen', 'boardGameScreen'].forEach(s => $(s).classList.add('hidden'));
 $(name).classList.remove('hidden');

 const showVaultBar = (name === 'lobbyScreen') && !!currentUser;
 $('vaultBottomBar').classList.toggle('hidden', !showVaultBar);

 const inRoom = (name === 'waitScreen' || name === 'gameScreen' || name === 'boardGameScreen') && !!roomCode;
 if(!inRoom){
  setChatOpen(false);
  $('centerChatPopup').classList.add('hidden');
 } else {
  attachChatDrawerToActiveStage();
 }
 if(name === 'gameScreen' || name === 'boardGameScreen'){
  $('headerRoomInfo').classList.remove('hidden');
  $('topRoomCode').textContent = 'ห้อง: ' + roomCode;
  if(proAutoEnabled) scheduleProAutoTick(400);
 } else {
  clearTimeout(proAutoTimer);
  $('headerRoomInfo').classList.add('hidden');
  if(isExpanded) setFullscreenUI(false);
  if(isBoardExpanded) setBoardFullscreenUI(false);
 }
 syncAimPowerHud();
}

function openActiveGameScreen(){
 if(roomGameType === 'chess' || roomGameType === 'checkers'){
  showScreen('boardGameScreen');
  renderBoardUI();
 } else {
  showScreen('gameScreen');
 }
 updateProButtonsUI();
 attachChatDrawerToActiveStage();
}

async function api(path, payload = null){
 const headers = {'Content-Type': 'application/json'};
 if(authToken) headers['Authorization'] = 'Bearer ' + authToken;
 const opts = payload ? {
  method: 'POST',
  headers,
  body: JSON.stringify(payload)
 } : {method: 'GET', headers};
 const res = await fetch(path, opts);
 return await res.json();
}

const GAME_TYPE_LABELS = {
 snooker: 'สนุกเกอร์',
 chess: 'หมากรุกสากล',
 checkers: 'หมากฮอส'
};

$('btnCreateRoom').onclick = async () => {
 ensureAudio();
 if(!currentUser){ showScreen('authScreen'); return; }
 $('lobbyError').textContent = '';
 rule = $('lobbyRule').value;
 roomGameType = selectedLobbyGameType;
 try {
  const res = await api('/api/create', {
   playerId,
   displayName: currentUser.display_name,
   gameType: roomGameType,
   rule,
   token: authToken
  });
  if(res.ok){
   roomCode = res.code;
   myRole = 0;
   matchSettled = false;
   boardFlip = false;
   playerNames = res.room.playerNames || [currentUser.display_name, 'ผู้เล่น 2'];
   resetChatState();
   const gLabel = GAME_TYPE_LABELS[roomGameType] || 'เกม';
   $('chatRoomTitle').textContent = 'แชท' + gLabel + ' #' + roomCode;
   $('waitGameTitle').textContent = 'รหัสห้อง' + gLabel + 'ของคุณ';
   $('displayRoomCode').textContent = roomCode;
   $('waitStatus').textContent = 'กำลังรอผู้เล่นคนที่ 2... (1/2)';
   $('btnStartFriend').classList.add('hidden');
   showScreen('waitScreen');
   startPolling();
  }
 } catch(e){ $('lobbyError').textContent = 'เชื่อมต่อเซิร์ฟเวอร์ไม่ได้'; }
};

$('btnJoinRoom').onclick = async () => {
 ensureAudio();
 if(!currentUser){ showScreen('authScreen'); return; }
 const code = $('inputRoomCode').value.trim().toUpperCase();
 if(code.length !== 3){
  $('lobbyError').textContent = 'กรุณาใส่รหัสห้องให้ครบ 3 ตัวอักษร/ตัวเลข';
  return;
 }
 $('lobbyError').textContent = '';
 try {
  const res = await api('/api/join', {
   code,
   playerId,
   displayName: currentUser.display_name,
   token: authToken
  });
  if(res.ok){
   roomCode = code;
   myRole = 1;
   matchSettled = false;
   roomGameType = res.room.gameType || 'snooker';
   boardFlip = (myRole === 1);
   resetChatState();
   const gLabel = GAME_TYPE_LABELS[roomGameType] || 'เกม';
   $('chatRoomTitle').textContent = 'แชท' + gLabel + ' #' + roomCode;
   applyServerState(res.room);
   if(res.room.messages){
    res.room.messages.forEach(m => {
     lastChatId = Math.max(lastChatId, m.id);
     appendChatMessage(m);
    });
   }
   openActiveGameScreen();
   startPolling();
  } else {
   $('lobbyError').textContent = res.error || 'ไม่พบห้องนี้';
  }
 } catch(e){ $('lobbyError').textContent = 'เกิดข้อผิดพลาดในการเข้าห้อง'; }
};

$('btnPlayAI').onclick = async () => {
 ensureAudio();
 aiDifficulty = $('waitAiDiff').value;
 const res = await api('/api/start_ai', {code: roomCode, playerId, difficulty: aiDifficulty});
 if(res.ok){
  boardFlip = false;
  applyServerState(res.room);
  openActiveGameScreen();
 }
};

$('btnStartFriend').onclick = async () => {
 ensureAudio();
 const res = await api('/api/start_game', {code: roomCode, playerId});
 if(res.ok){
  boardFlip = (myRole === 1);
  applyServerState(res.room);
  openActiveGameScreen();
 }
};

function leaveRoom(skipConfirm = false){
 const inActivePlay = !!roomCode && (!$('gameScreen').classList.contains('hidden') || !$('boardGameScreen').classList.contains('hidden')) && !matchSettled;
 if(inActivePlay && !skipConfirm){
  if(!confirm('⚠️ หากกดออกจากห้องตอนนี้ คะแนนที่ยังไม่ได้กด "หยุดเกม" จะหายฟรีและไม่ได้เงิน! ยืนยันออกจากห้องหรือไม่?')){
   return;
  }
 }
 stopPolling();
 clearTimeout(aiTimeout);
 clearTimeout(proAutoTimer);
 roomCode = null;
 moving = false;
 matchSettled = false;
 isActivelyTouchingShot = false;
 drag = null;
 globalOrbitDrag = null;
 pullDragState = null;
 boardSelected = null;
 boardValidMoves = [];
 syncAimPowerHud();
 resetChatState();
 if(isExpanded) setFullscreenUI(false);
 if(isBoardExpanded) setBoardFullscreenUI(false);
 showScreen(currentUser ? 'lobbyScreen' : 'authScreen');
}
$('btnLeaveWait').onclick = () => leaveRoom(true);
$('leaveGame').onclick = () => leaveRoom(false);

function startPolling(){
 stopPolling();
 pollTimer = setInterval(syncTick, 180);
}
function stopPolling(){
 if(pollTimer){ clearInterval(pollTimer); pollTimer = null; }
}

async function syncTick(){
 if(!roomCode || isSyncing) return;
 isSyncing = true;
 try {
  const isMyTurn = (roomGameType === 'snooker') && (player === myRole) && !moving && (gameMode === 'online' || myRole === 0);
  const c = cue();
  const currentAimPt = c ? {
   x: c.x + Math.cos(aimAngle) * 250,
   y: c.y + Math.sin(aimAngle) * 250
  } : aim;

  const res = await api('/api/sync', {
   code: roomCode,
   playerId,
   lastChatId,
   aim: isMyTurn ? currentAimPt : null
  });
  if(!res.ok) return;
  const r = res.room;
  roomGameType = r.gameType || roomGameType;
  if(Array.isArray(r.playerNames)) playerNames = r.playerNames;

  if(Array.isArray(res.newMessages) && res.newMessages.length > 0){
   for(const m of res.newMessages){
    lastChatId = Math.max(lastChatId, m.id);
    appendChatMessage(m);
   }
  }

  if(!$('waitScreen').classList.contains('hidden')){
   if(r.status === 'playing'){
    boardFlip = (myRole === 1 && r.mode === 'online');
    applyServerState(r);
    openActiveGameScreen();
    return;
   }
   if(r.players.length >= 2){
    const friendName = (r.playerNames && r.playerNames[1]) ? r.playerNames[1] : 'ผู้เล่น 2';
    $('waitStatus').textContent = 'คุณ ' + friendName + ' เข้าห้องแล้ว! (2/2) พร้อมเริ่มเกม';
    $('waitStatus').style.background = '#1f5e3b';
    $('btnStartFriend').classList.remove('hidden');
   } else {
    $('waitStatus').textContent = 'กำลังรอผู้เล่นคนที่ 2... (1/2)';
    $('btnStartFriend').classList.add('hidden');
   }
   return;
  }

  if(roomGameType === 'chess' || roomGameType === 'checkers'){
   if(r.version > stateVersion){
    applyServerState(r);
    if(proAutoEnabled && isMyBoardTurn() && boardWinner === null){
     scheduleProAutoTick(280);
    }
   }
   return;
  }

  remoteAim = (r.remoteAim && player !== myRole) ? r.remoteAim : null;

  if(r.shotSeq > lastShotSeq && r.lastShot){
   lastShotSeq = r.shotSeq;
   const s = r.lastShot;
   if(s.ballsBefore) balls = JSON.parse(JSON.stringify(s.ballsBefore));
   player = s.player;
   onRed = s.onRed;
   targetColor = s.targetColor;
   executePhysicsShot(s.dx, s.dy, s.power, true);
  } else if(!moving && r.version > stateVersion){
   applyServerState(r);
   if(proAutoEnabled && isMyTurnNow() && !matchSettled){
    scheduleProAutoTick(320);
   }
  }
 } catch(e){} finally {
  isSyncing = false;
 }
}

function applyServerState(r){
 stateVersion = r.version || 0;
 lastShotSeq = r.shotSeq || 0;
 roomGameType = r.gameType || 'snooker';
 gameMode = r.mode || 'online';
 aiDifficulty = r.aiDifficulty || 'medium';
 rule = r.rule || '6';
 if(Array.isArray(r.playerNames)) playerNames = r.playerNames;

 if(roomGameType === 'chess' || roomGameType === 'checkers'){
  const prevTurn = boardTurn;
  boardState = JSON.parse(JSON.stringify(r.board || []));
  boardTurn = r.boardTurn ?? 0;
  boardLastMove = r.boardLastMove || null;
  boardCaptured = r.boardCaptured || [[], []];
  boardWinner = r.boardWinner ?? null;
  boardMustContinue = r.boardMustContinue || null;
  boardSelected = null;
  boardValidMoves = [];
  if(prevTurn !== boardTurn && boardLastMove){
   playBoardMoveSFX(false, false, boardWinner !== null);
  }
  if(r.message) sayBoard(r.message);
  renderBoardUI();
  updateProButtonsUI();
  return;
 }

 balls = JSON.parse(JSON.stringify(r.balls));
 scores = r.scores.slice();
 player = r.turn;
 onRed = r.onRed;
 targetColor = r.targetColor;
 stats = Object.assign({shots:0, pots:0, fouls:0}, r.stats);
 moving = false;
 if(r.message) say(r.message);
 updateUI();
 updateProButtonsUI();
}

async function pushStateToServer(extra = {}){
 if(!roomCode) return;
 stateVersion++;
 await api('/api/update', Object.assign({
  code: roomCode,
  playerId,
  version: stateVersion,
  balls,
  scores,
  turn: player,
  onRed,
  targetColor,
  stats,
  message: $('message').textContent
 }, extra));
}

function updateUI(){
 const name1 = playerNames[0] || 'ผู้เล่น 1';
 const name2 = playerNames[1] || 'ผู้เล่น 2';
 const p1Title = myRole === 0 ? name1 + ' (คุณ)' : name1;
 const p2Title = gameMode === 'ai'
  ? 'AI (' + (aiDifficulty==='easy'?'ง่าย':aiDifficulty==='medium'?'ปานกลาง':'ยาก') + ')'
  : (myRole === 1 ? name2 + ' (คุณ)' : name2);

 $('score1').textContent = scores[0];
 $('score2').textContent = scores[1];
 $('fsScore1').textContent = scores[0];
 $('fsScore2').textContent = scores[1];
 $('p1name').textContent = p1Title;
 $('p2name').textContent = p2Title;
 $('fsP1Label').textContent = name1;
 $('fsP2Label').textContent = gameMode === 'ai' ? 'AI' : name2;

 const myTurn = isMyTurnNow();
 const opponentName = gameMode === 'ai' ? 'AI' : (myRole === 0 ? name2 : name1);
 const turnTxt = myTurn ? 'ตาของคุณ!' : (gameMode === 'ai' ? 'ตาของ AI...' : 'ตาของ ' + opponentName + '...');
 $('turn').textContent = myTurn ? 'ตาของคุณ! (เล็งและแทง)' : (gameMode === 'ai' ? 'ตาของ AI กำลังคิด...' : 'รอ ' + opponentName + ' แทง...');
 $('fsTurn').textContent = turnTxt;
 $('turn').style.borderColor = myTurn ? '#e2bd68' : '#3c4f46';

 $('cardP1').classList.toggle('active-turn', player === 0);
 $('cardP2').classList.toggle('active-turn', player === 1);
 $('fsCardP1').classList.toggle('fs-active', player === 0);
 $('fsCardP2').classList.toggle('fs-active', player === 1);

 $('shots').textContent = stats.shots;
 $('pots').textContent = stats.pots;
 $('fouls').textContent = stats.fouls;
 updateChalkUI();
 syncAimPowerHud();
}

function cue(){ return balls.find(b => b.color === 'white' && b.active); }
function speed(b){ return Math.hypot(b.vx, b.vy); }
function anyMoving(){ return balls.some(b => b.active && speed(b) > 1.2); }

function onBallEnteredPocket(b){
 b.active = false;
 b.vx = 0;
 b.vy = 0;
 playPocketDropSFX();

 if(b.color === 'white'){
  say('ลูกขาวลงหลุม! (ฟาวล์)');
  return;
 }

 potted.push(b.color);
 stats.pots++;

 const pts = values[b.color] || 1;
 const shooterIdx = player;
 scores[shooterIdx] = Number(scores[shooterIdx] || 0) + pts;
 const estCash = (scores[shooterIdx] / 2.0) * 10000.0;
 const shooterLabel = shooterIdx === 0 ? (playerNames[0] || 'ผู้เล่น 1') : (gameMode === 'ai' ? 'AI' : (playerNames[1] || 'ผู้เล่น 2'));
 say('🎯 ' + shooterLabel + ' แทงลง (' + b.color + ') +' + pts + ' แต้ม! (รวม ' + scores[shooterIdx] + ' แต้ม • กด "หยุดเกม" เพื่อรับ ' + fmtMoney(estCash) + ' บาท)');

 updateUI();
}

function onlyWhiteLeftOnTable(){
 const activeBalls = balls.filter(b => b.active);
 if(!activeBalls.length) return true;
 return activeBalls.every(b => b.color === 'white');
}

async function settleMatchWhenCleared(){
 if(matchSettled || rule === 'practice') return;
 matchSettled = true;

 const p1Pts = Number(scores[0] || 0);
 const p2Pts = Number(scores[1] || 0);
 const p1Money = (p1Pts / 2.0) * 10000.0;
 const p2Money = (p2Pts / 2.0) * 10000.0;

 const name1 = playerNames[0] || 'ผู้เล่น 1';
 const name2 = gameMode === 'ai' ? 'AI' : (playerNames[1] || 'ผู้เล่น 2');
 const winnerLabel = p1Pts > p2Pts ? name1 : (p2Pts > p1Pts ? name2 : 'เสมอ');

 const summaryMsg = 'ลูกหมดโต๊ะเหลือแค่ลูกขาว! ผู้ชนะ: ' + winnerLabel + ' • ' + name1 + ' ได้ ' + fmtMoney(p1Money) + ' บาท (' + p1Pts + ' คะแนน) • ' + name2 + ' ได้ ' + fmtMoney(p2Money) + ' บาท (' + p2Pts + ' คะแนน)';
 say(summaryMsg);

 if(currentUser){
  const myPts = (myRole === 0) ? p1Pts : p2Pts;
  try {
   const res = await api('/api/claim_points', {
    token: authToken,
    points: myPts,
    roomCode
   });
   if(res.ok){
    updateBalanceUI(res.balance);
   }
  } catch(e){}
 }
}

function collisions(){
 const active = balls.filter(b => b.active);
 for(let i = 0; i < active.length; i++){
  for(let j = i + 1; j < active.length; j++){
   let a = active[i], b = active[j], dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
   if(d < .001 || d >= R * 2) continue;
   let nx = dx / d, ny = dy / d, over = R * 2 - d;
   a.x -= nx * over * .5; a.y -= ny * over * .5;
   b.x += nx * over * .5; b.y += ny * over * .5;
   let rel = (b.vx - a.vx) * nx + (b.vy - a.vy) * ny;
   if(rel < 0){
    let imp = -(1 + .95) * rel / 2;
    a.vx -= imp * nx; a.vy -= imp * ny;
    b.vx += imp * nx; b.vy += imp * ny;
    if(a.color === 'white' && firstHit === null) firstHit = b.color;
    if(b.color === 'white' && firstHit === null) firstHit = a.color;
    playBallHitSFX(Math.min(1, Math.abs(rel) / 650));
   }
  }
 }
}

function isNearPocketMouth(x, y){
 return pockets.some(([px, py]) => Math.hypot(x - px, y - py) < 42);
}

function physics(dt){
 const subSteps = 3;
 const step = Math.min(dt, 0.025) / subSteps;
 for(let sIdx = 0; sIdx < subSteps; sIdx++){
  for(const b of balls){
   if(!b.active) continue;
   let s = speed(b);
   if(s > 0.35){
    b.x += b.vx * step; b.y += b.vy * step;
    let ns = Math.max(0, s - roll * step);
    if(ns < 2.2) ns = 0;
    b.vx = s > 0 ? (b.vx * (ns / s)) : 0;
    b.vy = s > 0 ? (b.vy * (ns / s)) : 0;
   } else {
    b.vx = 0; b.vy = 0;
   }

   let dropped = false;
   for(const [px, py] of pockets){
    if(Math.hypot(b.x - px, b.y - py) <= POCKET_CAPTURE_RADIUS){
     onBallEnteredPocket(b);
     dropped = true;
     break;
    }
   }
   if(dropped) continue;

   for(const [px, py] of pockets){
    const dPocket = Math.hypot(b.x - px, b.y - py);
    if(dPocket < 39 && dPocket > POCKET_CAPTURE_RADIUS){
     b.vx += ((px - b.x) / dPocket) * 260 * step;
     b.vy += ((py - b.y) / dPocket) * 260 * step;
    }
   }

   if(!isNearPocketMouth(b.x, b.y)){
    if(b.x < table.x + R){
     const impact = Math.abs(b.vx) / 700;
     b.x = table.x + R; b.vx = Math.abs(b.vx) * .82;
     if(impact > 0.12) playRailHitSFX(impact);
    }
    if(b.x > table.x + table.w - R){
     const impact = Math.abs(b.vx) / 700;
     b.x = table.x + table.w - R; b.vx = -Math.abs(b.vx) * .82;
     if(impact > 0.12) playRailHitSFX(impact);
    }
    if(b.y < table.y + R){
     const impact = Math.abs(b.vy) / 700;
     b.y = table.y + R; b.vy = Math.abs(b.vy) * .82;
     if(impact > 0.12) playRailHitSFX(impact);
    }
    if(b.y > table.y + table.h - R){
     const impact = Math.abs(b.vy) / 700;
     b.y = table.y + table.h - R; b.vy = -Math.abs(b.vy) * .82;
     if(impact > 0.12) playRailHitSFX(impact);
    }
   } else {
    b.x = Math.max(table.x - 12, Math.min(table.x + table.w + 12, b.x));
    b.y = Math.max(table.y - 12, Math.min(table.y + table.h + 12, b.y));
   }
  }
  collisions();
  for(const b of balls){
   if(!b.active) continue;
   for(const [px, py] of pockets){
    if(Math.hypot(b.x - px, b.y - py) <= POCKET_CAPTURE_RADIUS){
     onBallEnteredPocket(b);
     break;
    }
   }
  }
 }
 if(moving && !anyMoving()) finishShot();
}

function finishShot(){
 moving = false;
 for(const b of balls){ b.vx = 0; b.vy = 0; }
 let cb = cue(), whiteFoul = false;
 if(!cb){
  whiteFoul = true;
  let white = balls.find(b => b.color === 'white');
  white.active = true;
  white.x = table.x + table.w * .25;
  white.y = table.y + table.h / 2;
  white.vx = white.vy = 0;
  scores[1 - player] = Number(scores[1 - player] || 0) + 4;
  stats.fouls++;
 }

 if(whiteFoul){
  if(potted.length > 0){
   const redsLeft = balls.some(b => b.active && b.color === 'red');
   const colsPotted = potted.filter(c => c !== 'red');
   if(redsLeft && colsPotted.length > 0){
    respawnColors(colsPotted);
   }
  }
  player = 1 - player;
  say('ลูกขาวลงหลุม (ฟาวล์ +4 แต้มให้คู่แข่ง) • สลับตา');
 } else {
  if(potted.length > 0 && rule !== 'practice'){
   const redsLeft = balls.some(b => b.active && b.color === 'red');
   const colsPotted = potted.filter(c => c !== 'red');
   if(redsLeft && colsPotted.length > 0){
    respawnColors(colsPotted);
   }
   onRed = redsLeft ? !onRed : false;
   if(!onRed){
    const order = ['yellow','green','brown','blue','pink','black'];
    const nextCol = order.find(c => balls.some(b => b.active && b.color === c));
    if(nextCol) targetColor = nextCol;
   } else {
    targetColor = 'red';
   }
  }
  player = 1 - player;
  if(potted.length > 0){
   const myPts = scores[myRole] || 0;
   say('แทงลงหลุม! (แต้มคุณ: ' + myPts + ' แต้ม = ' + fmtMoney((myPts/2)*10000) + ' บาท) • สลับตา');
  } else {
   say(rule === 'practice' ? 'จบการแทง • สลับตา' : 'ไม่ลงหลุม • สลับตา');
  }
 }

 lastReplay = shotFrames.slice();
 shotFrames = [];
 potted = [];
 firstHit = null;
 updateUI();

 const clearedOnlyWhite = onlyWhiteLeftOnTable();

 if(gameMode === 'ai' && myRole === 0){
  pushStateToServer();
  if(clearedOnlyWhite){
   settleMatchWhenCleared();
  } else if(player === 1){
   clearTimeout(aiTimeout);
   aiTimeout = setTimeout(aiPlay, 850);
  }
 } else if(gameMode === 'online'){
  pushStateToServer();
  if(clearedOnlyWhite){
   settleMatchWhenCleared();
  } else if(proAutoEnabled && isMyTurnNow()){
   scheduleProAutoTick(350);
  }
 }
}

function respawnColors(cols){
 const tx = table.x, ty = table.y, tw = table.w, th = table.h, cy = ty + th / 2;
 const spotMap = {
  yellow: [tx + tw * .25, ty + th * .25],
  green:  [tx + tw * .25, ty + th * .75],
  brown:  [tx + tw * .25, cy],
  blue:   [tx + tw * .50, cy],
  pink:   [tx + tw * .62, cy],
  black:  [tx + tw * .88, cy]
 };
 for(const c of cols){
  const b = balls.find(x => x.color === c);
  if(b && spotMap[c]){
   b.active = true;
   b.x = spotMap[c][0];
   b.y = spotMap[c][1];
   b.vx = 0; b.vy = 0;
  }
 }
}

/* ยิงพุ่งตรงไปตามเส้นช่วยเล็ง (aimAngle) เสมอ ไม่เบี่ยงตามนิ้วตอนปล่อย */
function executePhysicsShot(dx, dy, p, fromRemote = false){
 const b = cue();
 if(!b) return;
 let d = Math.hypot(dx, dy);
 if(d < 0.001) return;

 ensureAudio();
 isActivelyTouchingShot = false;
 drag = null;
 globalOrbitDrag = null;
 pullDragState = null;
 syncAimPowerHud();

 const guideAngle = fromRemote ? Math.atan2(dy, dx) : aimAngle;
 let finalLaunchAngle = guideAngle;
 let actualPower = p;

 if(!fromRemote && !proAutoEnabled){
  const wear = Math.max(0, (100 - chalkLevel) / 100);
  chalkLevel = Math.max(0, chalkLevel - (10 + p * 0.16));
  updateChalkUI();

  if(chalkLevel <= 15 && Math.random() < Math.min(0.75, 0.35 + (15 - chalkLevel) * 0.03)){
   const driftDir = (Math.random() < 0.5 ? -1 : 1);
   finalLaunchAngle = guideAngle + driftDir * (0.14 + wear * 0.24);
   actualPower = Math.max(15, p * (0.72 + Math.random() * 0.2));
   miscueShake = 11;
   playCueStrikeSFX(0.35);
   say('หัวคิวลื่น/ไม่แม่น! ลืมฝนหัวคิว • กด "ฝนหัวไม้คิว" เพื่อให้แทงแม่นเหมือนของจริง');
  } else if(wear > 0.12){
   const scatter = Math.pow(wear, 1.35) * 0.22 * (1 + (p / 100) * 0.6);
   finalLaunchAngle = guideAngle + (Math.random() - 0.5) * 2 * scatter;
  }
 }

 aimAngle = guideAngle;
 aim = {
  x: b.x + Math.cos(guideAngle) * 340,
  y: b.y + Math.sin(guideAngle) * 340
 };
 b.vx = Math.cos(finalLaunchAngle) * (190 + actualPower * 7.2);
 b.vy = Math.sin(finalLaunchAngle) * (190 + actualPower * 7.2);
 moving = true;
 firstHit = null;
 potted = [];
 stats.shots++;
 shotFrames = [];
 playCueStrikeSFX(actualPower / 100);
 updateUI();
}

async function triggerShot(dx, dy, p){
 const b = cue();
 if(!b || moving || !isMyTurnNow()) return;

 const strictAngle = aimAngle;
 const shotDx = Math.cos(strictAngle) * 240;
 const shotDy = Math.sin(strictAngle) * 240;
 const ballsBefore = JSON.parse(JSON.stringify(balls));
 executePhysicsShot(shotDx, shotDy, p, false);

 if(roomCode){
  lastShotSeq++;
  await api('/api/shoot', {
   code: roomCode,
   playerId,
   shotSeq: lastShotSeq,
   shot: {
    dx: shotDx, dy: shotDy, power: p,
    player, onRed, targetColor,
    ballsBefore
   }
  });
 }
}

function aiPlay(){
 if(gameMode !== 'ai' || player !== 1 || moving) return;
 const c = cue();
 if(!c) return;
 let targets = balls.filter(b => b.active && b.color !== 'white');
 if(!targets.length) return;

 let bestScore = -999, bestDx = 0, bestDy = 0;
 for(const t of targets){
  for(const [px, py] of pockets){
   const toPocketX = px - t.x, toPocketY = py - t.y;
   const distP = Math.hypot(toPocketX, toPocketY) || 1;
   const ghostX = t.x - (toPocketX / distP) * (R * 1.95);
   const ghostY = t.y - (toPocketY / distP) * (R * 1.95);
   const shotX = ghostX - c.x, shotY = ghostY - c.y;
   const distC = Math.hypot(shotX, shotY) || 1;
   const align = ((shotX/distC)*(toPocketX/distP)) + ((shotY/distC)*(toPocketY/distP));
   const sc = align * 100 - distP * 0.05 - distC * 0.03;
   if(sc > bestScore){
    bestScore = sc;
    bestDx = shotX;
    bestDy = shotY;
   }
  }
 }

 const err = aiDifficulty === 'easy' ? 0.14 : (aiDifficulty === 'medium' ? 0.055 : 0.015);
 const dist = Math.hypot(bestDx, bestDy) || 100;
 const dx = bestDx + (Math.random() - 0.5) * dist * err;
 const dy = bestDy + (Math.random() - 0.5) * dist * err;
 const pwr = aiDifficulty === 'easy' ? 45 : (aiDifficulty === 'medium' ? 62 : 76);

 aimAngle = Math.atan2(dy, dx);

 setTimeout(() => {
  if(gameMode === 'ai' && player === 1 && !moving){
   executePhysicsShot(dx, dy, pwr, false);
  }
 }, 550);
}

function rounded(x, y, w, h, r, color){
 ctx.fillStyle = color;
 ctx.beginPath();
 ctx.roundRect(x, y, w, h, r);
 ctx.fill();
}

function drawRealistic2DCueStick(c, ang, pullBack, shakeX = 0){
 const nx = Math.cos(ang), ny = Math.sin(ang);
 const px = -ny, py = nx;
 const tipX = c.x - nx * (22 + pullBack) + shakeX;
 const tipY = c.y - ny * (22 + pullBack) + shakeX;
 const buttX = c.x - nx * (240 + pullBack) + shakeX;
 const buttY = c.y - ny * (240 + pullBack) + shakeX;

 ctx.save();
 ctx.strokeStyle = 'rgba(0,0,0,0.42)';
 ctx.lineWidth = 8;
 ctx.lineCap = 'round';
 ctx.beginPath();
 ctx.moveTo(tipX + px * 6, tipY + py * 6 + 5);
 ctx.lineTo(buttX + px * 11, buttY + py * 11 + 5);
 ctx.stroke();

 const woodGrad = ctx.createLinearGradient(tipX, tipY, buttX, buttY);
 woodGrad.addColorStop(0.0, '#f7e6c4');
 woodGrad.addColorStop(0.32, '#ddb073');
 woodGrad.addColorStop(0.35, '#1a232e');
 woodGrad.addColorStop(0.38, '#8d4925');
 woodGrad.addColorStop(0.75, '#5b2a14');
 woodGrad.addColorStop(1.0, '#1e110b');

 ctx.strokeStyle = woodGrad;
 ctx.lineWidth = 7.5;
 ctx.beginPath();
 ctx.moveTo(tipX, tipY);
 ctx.lineTo(buttX, buttY);
 ctx.stroke();

 ctx.strokeStyle = '#fff9eb';
 ctx.lineWidth = 6.5;
 ctx.beginPath();
 ctx.moveTo(tipX - nx * 2, tipY - ny * 2);
 ctx.lineTo(tipX - nx * 8, tipY - ny * 8);
 ctx.stroke();

 ctx.strokeStyle = chalkLevel > 20 ? '#2c94ff' : '#9aa5ad';
 ctx.lineWidth = 6.5;
 ctx.beginPath();
 ctx.moveTo(tipX + nx * 1.5, tipY + ny * 1.5);
 ctx.lineTo(tipX - nx * 2, tipY - ny * 2);
 ctx.stroke();
 ctx.restore();
}

function drawTop2D(){
 ctx.clearRect(0, 0, W, H);
 rounded(48, 25, 1104, 650, 30, '#3b2114');
 rounded(60, 35, 1080, 630, 25, '#9a6136');
 rounded(80, 50, 1040, 600, 15, '#c28b50');
 rounded(table.x, table.y, table.w, table.h, 8, '#126b46');
 ctx.strokeStyle = '#3a9a6a';
 ctx.lineWidth = 5;
 ctx.strokeRect(table.x + 2, table.y + 2, table.w - 4, table.h - 4);

 ctx.strokeStyle = '#c6d9c7';
 ctx.lineWidth = 2;
 ctx.beginPath();
 ctx.moveTo(table.x + table.w * .25, table.y + 4);
 ctx.lineTo(table.x + table.w * .25, table.y + table.h - 4);
 ctx.stroke();
 ctx.beginPath();
 ctx.arc(table.x + table.w * .25, table.y + table.h / 2, table.h * .12, -Math.PI / 2, Math.PI / 2);
 ctx.stroke();

 for(const [x, y] of pockets){
  ctx.fillStyle = '#160e0a';
  ctx.beginPath();
  ctx.arc(x, y, 28, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = '#50331f';
  ctx.lineWidth = 3;
  ctx.stroke();
 }

 for(const b of balls){
  if(!b.active) continue;
  ctx.shadowColor = '#0009';
  ctx.shadowBlur = 7;
  ctx.shadowOffsetY = 3;
  let grad = ctx.createRadialGradient(b.x - 4, b.y - 5, 1, b.x, b.y, R + 2);
  grad.addColorStop(0, '#fff');
  grad.addColorStop(.22, colors[b.color]);
  grad.addColorStop(1, '#151515');
  ctx.fillStyle = grad;
  ctx.beginPath();
  ctx.arc(b.x, b.y, R, 0, Math.PI * 2);
  ctx.fill();
  ctx.shadowBlur = 0;
  ctx.shadowOffsetY = 0;
  ctx.strokeStyle = '#ffffff55';
  ctx.lineWidth = 1;
  ctx.stroke();
 }

 const c = cue();
 const myTurn = isMyTurnNow();
 if(c && !moving && myTurn){
  let ang = aimAngle;
  let nx = Math.cos(ang), ny = Math.sin(ang);
  if(guide){
   ctx.save();
   ctx.setLineDash([9, 8]);
   ctx.strokeStyle = '#fff9';
   ctx.lineWidth = 2.4;
   ctx.beginPath();
   ctx.moveTo(c.x, c.y);
   ctx.lineTo(c.x + nx * 460, c.y + ny * 460);
   ctx.stroke();
   ctx.restore();
  }
  let pullBack = drag ? Math.min(85, Math.hypot(c.x - drag.last.x, c.y - drag.last.y) * 0.3) : ((power - 10) / 90) * 35;
  drawRealistic2DCueStick(c, ang, pullBack, 0);
 }
}

function clipSegmentToNearPlane(p1, p2, nearZ){
 const d1 = p1.depth - nearZ;
 const d2 = p2.depth - nearZ;
 if(d1 >= 0 && d2 >= 0) return [p1, p2];
 if(d1 < 0 && d2 < 0) return null;
 const t = d1 / (d1 - d2);
 const mid = {
  x: p1.x + (p2.x - p1.x) * t,
  y: p1.y + (p2.y - p1.y) * t,
  z: p1.z + (p2.z - p1.z) * t,
  depth: nearZ
 };
 return d1 < 0 ? [mid, p2] : [p1, mid];
}

function drawCue3D(){
 const bgGrad = ctx.createLinearGradient(0, 0, 0, H);
 bgGrad.addColorStop(0, '#140b12');
 bgGrad.addColorStop(0.42, '#24131d');
 bgGrad.addColorStop(0.56, '#181016');
 bgGrad.addColorStop(1, '#0c080b');
 ctx.fillStyle = bgGrad;
 ctx.fillRect(0, 0, W, H);

 const lampGlow = ctx.createRadialGradient(W * 0.5, 65, 25, W * 0.5, 210, 660);
 lampGlow.addColorStop(0, 'rgba(255, 216, 128, 0.25)');
 lampGlow.addColorStop(0.5, 'rgba(212, 162, 68, 0.08)');
 lampGlow.addColorStop(1, 'rgba(0, 0, 0, 0)');
 ctx.fillStyle = lampGlow;
 ctx.fillRect(0, 0, W, H * 0.65);

 const c = cue();
 const myTurn = isMyTurnNow();

 const fwdX = Math.cos(camYaw);
 const fwdY = Math.sin(camYaw);
 const rightX = -fwdY;
 const rightY = fwdX;

 const fov = 540;
 const horizonY = H * (0.47 - camPitch * 0.34);
 const nearZ = 18;

 function toCam(wx, wy, wz = 0){
  const dx = wx - camPos.x;
  const dy = wy - camPos.y;
  return {
   x: dx * rightX + dy * rightY,
   y: wz - camPos.z,
   z: wz,
   depth: dx * fwdX + dy * fwdY
  };
 }

 function projectCamPt(pt){
  const z = Math.max(nearZ, pt.depth);
  const scale = fov / z;
  return {
   x: W * 0.5 + pt.x * scale,
   y: horizonY - pt.y * scale,
   scale,
   depth: z
  };
 }

 function drawWorldPoly(worldPts, wz, fillStyle, strokeStyle, lineWidth = 2){
  const camPts = worldPts.map(([wx, wy]) => toCam(wx, wy, wz));
  const clipped = [];
  for(let i = 0; i < camPts.length; i++){
   const a = camPts[i];
   const b = camPts[(i + 1) % camPts.length];
   const da = a.depth - nearZ;
   const db = b.depth - nearZ;
   if(da >= 0 && db >= 0){
    clipped.push(b);
   } else if(da >= 0 && db < 0){
    const t = da / (da - db);
    clipped.push({x: a.x + (b.x - a.x)*t, y: a.y + (b.y - a.y)*t, depth: nearZ});
   } else if(da < 0 && db >= 0){
    const t = da / (da - db);
    clipped.push({x: a.x + (b.x - a.x)*t, y: a.y + (b.y - a.y)*t, depth: nearZ});
    clipped.push(b);
   }
  }
  if(clipped.length < 3) return;
  ctx.beginPath();
  clipped.forEach((pt, idx) => {
   const sp = projectCamPt(pt);
   if(idx === 0) ctx.moveTo(sp.x, sp.y);
   else ctx.lineTo(sp.x, sp.y);
  });
  ctx.closePath();
  if(fillStyle){ ctx.fillStyle = fillStyle; ctx.fill(); }
  if(strokeStyle){ ctx.strokeStyle = strokeStyle; ctx.lineWidth = lineWidth; ctx.stroke(); }
 }

 const floorPoly = [
  [table.x - 1800, table.y - 1600],
  [table.x + table.w + 1800, table.y - 1600],
  [table.x + table.w + 1800, table.y + table.h + 1600],
  [table.x - 1800, table.y + table.h + 1600]
 ];
 drawWorldPoly(floorPoly, -150, '#2a0d16', 'rgba(226,189,104,0.14)', 2);

 ctx.strokeStyle = 'rgba(226, 189, 104, 0.10)';
 ctx.lineWidth = 1.5;
 for(let gx = table.x - 1600; gx <= table.x + table.w + 1600; gx += 200){
  const pA = toCam(gx, table.y - 1600, -149.5);
  const pB = toCam(gx, table.y + table.h + 1600, -149.5);
  const seg = clipSegmentToNearPlane(pA, pB, nearZ);
  if(seg){
   const s1 = projectCamPt(seg[0]), s2 = projectCamPt(seg[1]);
   ctx.beginPath(); ctx.moveTo(s1.x, s1.y); ctx.lineTo(s2.x, s2.y); ctx.stroke();
  }
 }

 const wallY = table.y - 1350;
 const wTL = toCam(table.x - 1700, wallY, 640);
 const wTR = toCam(table.x + table.w + 1700, wallY, 640);
 const wBR = toCam(table.x + table.w + 1700, wallY, -150);
 const wBL = toCam(table.x - 1700, wallY, -150);
 if(wTL.depth >= nearZ && wTR.depth >= nearZ){
  const pTL = projectCamPt(wTL), pTR = projectCamPt(wTR), pBR = projectCamPt(wBR), pBL = projectCamPt(wBL);
  ctx.fillStyle = 'rgba(26, 12, 20, 0.80)';
  ctx.beginPath();
  ctx.moveTo(pTL.x, pTL.y); ctx.lineTo(pTR.x, pTR.y); ctx.lineTo(pBR.x, pBR.y); ctx.lineTo(pBL.x, pBL.y);
  ctx.closePath(); ctx.fill();

  ctx.strokeStyle = 'rgba(226, 189, 104, 0.55)';
  ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(pTL.x, pTL.y + (pBL.y - pTL.y)*0.22); ctx.lineTo(pTR.x, pTR.y + (pBR.y - pTR.y)*0.22); ctx.stroke();

  const signC = toCam(table.x + table.w * 0.5, wallY + 4, 270);
  if(signC.depth >= nearZ){
   const sp = projectCamPt(signC);
   const sw = Math.max(40, 360 * sp.scale);
   const sh = Math.max(16, 80 * sp.scale);
   ctx.fillStyle = 'rgba(15, 9, 13, 0.92)';
   ctx.strokeStyle = '#e2bd68';
   ctx.lineWidth = Math.max(1.5, 3 * sp.scale);
   ctx.beginPath(); ctx.roundRect(sp.x - sw/2, sp.y - sh/2, sw, sh, 8 * sp.scale); ctx.fill(); ctx.stroke();
   ctx.fillStyle = '#e2bd68';
   ctx.font = '900 ' + Math.max(10, Math.round(24 * sp.scale)) + 'px sans-serif';
   ctx.textAlign = 'center';
   ctx.fillText('NEXORA CASINO LOUNGE', sp.x, sp.y + sh * 0.14);
   ctx.textAlign = 'left';
  }
 }

 const pad = 52;
 const outerPoly = [
  [table.x - pad, table.y - pad],
  [table.x + table.w + pad, table.y - pad],
  [table.x + table.w + pad, table.y + table.h + pad],
  [table.x - pad, table.y + table.h + pad]
 ];
 const innerPoly = [
  [table.x, table.y],
  [table.x + table.w, table.y],
  [table.x + table.w, table.y + table.h],
  [table.x, table.y + table.h]
 ];

 drawWorldPoly(outerPoly, -18, '#2b170c', '#140a05', 3);
 drawWorldPoly(outerPoly, 12, '#7d4b24', '#d4a244', 3);

 const feltGrad = ctx.createLinearGradient(0, horizonY - 20, 0, H);
 feltGrad.addColorStop(0, '#0e5838');
 feltGrad.addColorStop(1, '#167c4f');
 drawWorldPoly(innerPoly, 0, feltGrad, '#2ea16e', 3);

 ctx.save();
 ctx.strokeStyle = 'rgba(6, 36, 22, 0.24)';
 ctx.lineWidth = 1;
 for(let fx = table.x + 25; fx < table.x + table.w; fx += 35){
  const fA = toCam(fx, table.y + 4, 0.1);
  const fB = toCam(fx, table.y + table.h - 4, 0.1);
  const segF = clipSegmentToNearPlane(fA, fB, nearZ);
  if(segF){
   const s1 = projectCamPt(segF[0]), s2 = projectCamPt(segF[1]);
   ctx.beginPath(); ctx.moveTo(s1.x, s1.y); ctx.lineTo(s2.x, s2.y); ctx.stroke();
  }
 }
 ctx.restore();

 const bLineA = toCam(table.x + table.w * 0.25, table.y, 0.2);
 const bLineB = toCam(table.x + table.w * 0.25, table.y + table.h, 0.2);
 const segB = clipSegmentToNearPlane(bLineA, bLineB, nearZ);
 if(segB){
  const p1 = projectCamPt(segB[0]), p2 = projectCamPt(segB[1]);
  ctx.strokeStyle = 'rgba(225,245,230,0.45)';
  ctx.lineWidth = 2;
  ctx.beginPath(); ctx.moveTo(p1.x, p1.y); ctx.lineTo(p2.x, p2.y); ctx.stroke();
 }

 const dCenterX = table.x + table.w * 0.25, dCenterY = table.y + table.h / 2, dRad = table.h * 0.12;
 ctx.strokeStyle = 'rgba(225,245,230,0.45)';
 ctx.lineWidth = 2;
 ctx.beginPath();
 let startedArc = false;
 for(let a = -Math.PI/2; a <= Math.PI/2 + 0.01; a += 0.12){
  const ptC = toCam(dCenterX + Math.cos(a)*dRad, dCenterY + Math.sin(a)*dRad, 0.2);
  if(ptC.depth >= nearZ){
   const sp = projectCamPt(ptC);
   if(!startedArc){ ctx.moveTo(sp.x, sp.y); startedArc = true; }
   else ctx.lineTo(sp.x, sp.y);
  }
 }
 ctx.stroke();

 /* แสดงเส้นช่วยเล็งเฉพาะตอนที่ยังไม่ยิงและถึงตาตัวเองเล็งเท่านั้น */
 if(c && !moving && guide && myTurn && !(drag && drag.mode === 'orbit360')){
  const aimFwdX = Math.cos(aimAngle), aimFwdY = Math.sin(aimAngle);
  const gA = toCam(c.x + aimFwdX * 16, c.y + aimFwdY * 16, 0.5);
  const gB = toCam(c.x + aimFwdX * 340, c.y + aimFwdY * 340, 0.5);
  const segG = clipSegmentToNearPlane(gA, gB, nearZ);
  if(segG){
   const p1 = projectCamPt(segG[0]), p2 = projectCamPt(segG[1]);
   ctx.save();
   ctx.setLineDash([8, 8]);
   ctx.strokeStyle = chalkLevel > 25 ? 'rgba(255,255,255,0.82)' : 'rgba(255,150,150,0.45)';
   ctx.lineWidth = 2.2;
   ctx.beginPath(); ctx.moveTo(p1.x, p1.y); ctx.lineTo(p2.x, p2.y); ctx.stroke();
   ctx.restore();
  }
 }

 const renderItems = [];
 for(const [px, py] of pockets){
  const ptC = toCam(px, py, 0.3);
  if(ptC.depth >= nearZ) renderItems.push({type: 'pocket', depth: ptC.depth, proj: projectCamPt(ptC)});
 }
 for(const b of balls){
  if(!b.active) continue;
  const ptC = toCam(b.x, b.y, R);
  if(ptC.depth >= nearZ) renderItems.push({type: 'ball', depth: ptC.depth, proj: projectCamPt(ptC), ball: b});
 }
 renderItems.sort((a, b) => b.depth - a.depth);

 for(const item of renderItems){
  if(item.type === 'pocket'){
   const rad = Math.max(4, 28 * item.proj.scale);
   ctx.fillStyle = '#090605';
   ctx.beginPath();
   ctx.ellipse(item.proj.x, item.proj.y, rad, rad * 0.65, 0, 0, Math.PI * 2);
   ctx.fill();
   ctx.strokeStyle = '#4a2e1b';
   ctx.lineWidth = Math.max(1.5, 3 * item.proj.scale);
   ctx.stroke();
  } else if(item.type === 'ball'){
   const b = item.ball;
   const rad = Math.max(3, R * item.proj.scale);
   ctx.fillStyle = 'rgba(0,0,0,0.45)';
   ctx.beginPath();
   ctx.ellipse(item.proj.x, item.proj.y + rad * 0.75, rad * 1.05, rad * 0.4, 0, 0, Math.PI * 2);
   ctx.fill();

   const g = ctx.createRadialGradient(
    item.proj.x - rad * 0.32,
    item.proj.y - rad * 0.35,
    rad * 0.1,
    item.proj.x,
    item.proj.y,
    rad
   );
   g.addColorStop(0, '#ffffff');
   g.addColorStop(0.24, colors[b.color]);
   g.addColorStop(1, '#121212');
   ctx.fillStyle = g;
   ctx.beginPath();
   ctx.arc(item.proj.x, item.proj.y, rad, 0, Math.PI * 2);
   ctx.fill();
  }
 }

 /* ไม้คิว 3D จะแสดงเฉพาะตอนที่ถึงตาตัวเองยิงและลูกยังไม่วิ่ง (พอยิงเสร็จจะหายไป และกลับมาอีกทีตอนถึงตาคุณยิง) */
 if(myTurn && !moving && c){
  const pullFromPower = ((power - 10) / 90) * 34;
  const pullFromDrag = (drag && drag.mode !== 'orbit360') ? Math.min(48, Math.hypot(drag.last.x - drag.start.x, drag.last.y - drag.start.y) * 0.25) : 0;
  const cuePullY = Math.max(pullFromPower, pullFromDrag);
  const shakeX = miscueShake > 0 ? (Math.random() - 0.5) * miscueShake : 0;
  const cueCenterX = W * 0.5 + shakeX;
  const cueTipY = H - 152 + cuePullY;
  const cueButtY = H + 28 + cuePullY;

  ctx.save();
  ctx.lineCap = 'round';
  ctx.strokeStyle = 'rgba(0,0,0,0.45)';
  ctx.lineWidth = 22;
  ctx.beginPath(); ctx.moveTo(cueCenterX + 14, cueTipY + 18); ctx.lineTo(cueCenterX + 26, cueButtY + 18); ctx.stroke();

  const shaftGrad = ctx.createLinearGradient(cueCenterX - 18, cueTipY, cueCenterX + 18, cueTipY);
  shaftGrad.addColorStop(0.0, '#7a451c');
  shaftGrad.addColorStop(0.25, '#f5deb3');
  shaftGrad.addColorStop(0.55, '#e0b377');
  shaftGrad.addColorStop(0.85, '#9c5b28');
  shaftGrad.addColorStop(1.0, '#4a260c');

  ctx.strokeStyle = shaftGrad;
  ctx.lineWidth = 17;
  ctx.beginPath(); ctx.moveTo(cueCenterX, cueTipY); ctx.lineTo(cueCenterX, cueButtY); ctx.stroke();

  ctx.strokeStyle = '#fffdf7';
  ctx.lineWidth = 14;
  ctx.beginPath(); ctx.moveTo(cueCenterX, cueTipY + 6); ctx.lineTo(cueCenterX, cueTipY); ctx.stroke();

  ctx.strokeStyle = chalkLevel > 20 ? '#2994ff' : '#9aa5ad';
  ctx.lineWidth = 14;
  ctx.beginPath(); ctx.moveTo(cueCenterX, cueTipY); ctx.lineTo(cueCenterX, cueTipY - 5.5); ctx.stroke();

  if(chalkAnim > 0){
   ctx.strokeStyle = 'rgba(77, 171, 255, ' + (chalkAnim * 0.85) + ')';
   ctx.lineWidth = 3;
   ctx.beginPath(); ctx.arc(cueCenterX, cueTipY - 4, 18 + (1 - chalkAnim) * 18, 0, Math.PI * 2); ctx.stroke();
  }
  ctx.restore();
 }
}

function draw(){
 if(viewMode === 'top2d') drawTop2D();
 else drawCue3D();
}

function pos(e){
 let r = canvas.getBoundingClientRect();
 let clientX = e.touches ? e.touches[0].clientX : e.clientX;
 let clientY = e.touches ? e.touches[0].clientY : e.clientY;
 return {
  x: (clientX - r.left) * W / Math.max(1, r.width),
  y: (clientY - r.top) * H / Math.max(1, r.height)
 };
}

/* เลื่อนมุมมองรอบโต๊ะ 360° ได้ทุกจุดบนหน้าจอหลังยิงเสร็จ (ทั้งบนแคนวาสและรอบนอกบนหน้าจอ) */
window.addEventListener('pointerdown', e => {
 if(e.target.closest('button, input, select, .chat-header, .in-stage-chat-box, .center-chat-popup, .modal-card, .pull-power-pad')) return;
 if(e.target === canvas) return;
 if(!canOrbitTable360Now()) return;

 ensureAudio();
 globalOrbitDrag = {
  lastClientX: e.clientX,
  lastClientY: e.clientY
 };
});

window.addEventListener('pointermove', e => {
 if(!globalOrbitDrag) return;
 if(!canOrbitTable360Now()){
  globalOrbitDrag = null;
  return;
 }
 const dx = e.clientX - globalOrbitDrag.lastClientX;
 const dy = e.clientY - globalOrbitDrag.lastClientY;
 globalOrbitDrag.lastClientX = e.clientX;
 globalOrbitDrag.lastClientY = e.clientY;

 railOrbitAngle -= dx * 0.0085;
 railHeight = Math.max(140, Math.min(1150, railHeight + dy * 2.2));
});

window.addEventListener('pointerup', () => {
 globalOrbitDrag = null;
});
window.addEventListener('pointercancel', () => {
 globalOrbitDrag = null;
});

function onCanvasPointerDown(e){
 ensureAudio();
 const p = pos(e);
 const myTurn = isMyTurnNow();

 /* หลังยิงเสร็จแล้วหรือยังไม่ถึงตาตัวเอง: ลากตรงไหนบนโต๊ะก็หมุนดูรอบโต๊ะ 360° ได้หมด */
 if(moving || !myTurn){
  isActivelyTouchingShot = false;
  drag = {mode: 'orbit360', last: p};
  syncAimPowerHud();
  return;
 }

 /* ถึงตาตัวเองและลูกหยุดนิ่ง: ลากซ้าย-ขวาหมุนเล็งรอบทิศ 360° และลากขึ้น-ลงปรับแรงแทง โดยลูกจะพุ่งตรงตามเส้นช่วยเล็งเสมอ */
 isActivelyTouchingShot = true;
 drag = {mode: 'aim3d', start: p, last: p, startAngle: aimAngle, startPower: power};
 syncAimPowerHud();
}

function onCanvasPointerMove(e){
 if(!drag) return;
 const p = pos(e);
 if(drag.mode === 'orbit360'){
  const dx = p.x - drag.last.x;
  const dy = p.y - drag.last.y;
  railOrbitAngle -= dx * 0.0075;
  railHeight = Math.max(140, Math.min(1150, railHeight + dy * 1.9));
  drag.last = p;
  return;
 }
 if(!isMyTurnNow() || moving) return;
 isActivelyTouchingShot = true;
 syncAimPowerHud();

 if(viewMode === 'top2d'){
  let c = cue();
  if(!c) return;
  let dx = p.x - c.x, dy = p.y - c.y;
  if(Math.hypot(dx, dy) > 8){
   aimAngle = Math.atan2(dy, dx);
  }
  const dist = Math.hypot(dx, dy);
  setPowerValue(10 + Math.min(90, dist * 0.35));
  aim = {x: c.x + Math.cos(aimAngle) * 340, y: c.y + Math.sin(aimAngle) * 340};
  drag.last = p;
 } else {
  const deltaX = p.x - drag.start.x;
  const deltaY = p.y - drag.start.y;
  aimAngle = drag.startAngle + deltaX * 0.0055;
  const nextPower = drag.startPower - deltaY * 0.24;
  setPowerValue(nextPower);
  const c = cue();
  if(c){
   aim = {x: c.x + Math.cos(aimAngle) * 340, y: c.y + Math.sin(aimAngle) * 340};
  }
  drag.last = p;
 }
}

function onCanvasPointerUp(){
 isActivelyTouchingShot = false;
 syncAimPowerHud();
 if(!drag) return;
 if(drag.mode === 'orbit360'){
  drag = null;
  return;
 }
 drag = null;
 let c = cue();
 if(!c || moving || !isMyTurnNow()) return;

 /* พุ่งตรงไปตามเส้นช่วยเล็ง (aimAngle) เสมอ */
 const shotDx = Math.cos(aimAngle) * 240;
 const shotDy = Math.sin(aimAngle) * 240;
 triggerShot(shotDx, shotDy, power);
}

canvas.addEventListener('pointerdown', onCanvasPointerDown);
canvas.addEventListener('pointermove', onCanvasPointerMove);
canvas.addEventListener('pointerup', onCanvasPointerUp);
canvas.addEventListener('pointercancel', onCanvasPointerUp);

$('power').oninput = e => setPowerValue(parseFloat(e.target.value));
$('guide').onchange = e => guide = e.target.checked;

$('rack').onclick = async () => {
 if(!roomCode) return;
 matchSettled = false;
 const res = await api('/api/reset', {code: roomCode, playerId});
 if(res.ok){
  applyServerState(res.room);
  if(proAutoEnabled) scheduleProAutoTick(350);
 }
};

$('replay').onclick = () => {
 if(!lastReplay.length){ say('ยังไม่มีรีเพลย์การแทงล่าสุด'); return; }
 moving = false;
 clearInterval(replayTimer);
 let i = 0;
 say('กำลังเล่นรีเพลย์การแทงล่าสุด...');
 replayTimer = setInterval(() => {
  if(i >= lastReplay.length){ clearInterval(replayTimer); say('จบริเพลย์'); return; }
  balls = JSON.parse(JSON.stringify(lastReplay[i++]));
 }, 22);
};

$('sound').onclick = () => {
 sound = !sound;
 const label = 'เสียง: ' + (sound ? 'เปิด' : 'ปิด');
 $('sound').textContent = label;
 $('btnBoardSound').textContent = label;
 if(sound) ensureAudio();
};

let last = performance.now();
function loop(now){
 let dt = Math.min(.05, (now - last) / 1000);
 last = now;
 if(chalkAnim > 0) chalkAnim = Math.max(0, chalkAnim - dt * 2.2);
 if(miscueShake > 0) miscueShake = Math.max(0, miscueShake - dt * 36);

 updateCameraStance(dt);
 if(moving){
  physics(dt);
  if(shotFrames.length < 320){
   shotFrames.push(JSON.parse(JSON.stringify(balls)));
  }
 }
 draw();
 requestAnimationFrame(loop);
}

restoreSession();
requestAnimationFrame(loop);
})();
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return Response(HTML, mimetype="text/html; charset=utf-8")


@app.route("/api/gold/market", methods=["GET", "POST"])
def api_gold_market():
    market = get_live_gold_market()
    return jsonify({"ok": True, "market": market})


def _get_user_vault(conn, username):
    rows = conn.execute(
        "SELECT id, label, weight_val, unit, purity, stamp_code, serial_no, price, created_at FROM gold_inventory WHERE username = ? ORDER BY id DESC",
        (username,)
    ).fetchall()
    return [
        {
            "id": r[0],
            "label": r[1],
            "weight_val": r[2],
            "unit": r[3],
            "purity": r[4],
            "stamp": r[5],
            "serial_no": r[6],
            "price": r[7],
            "created_at": r[8],
        }
        for r in rows
    ]


@app.route("/api/gold/vault", methods=["GET", "POST"])
def api_gold_vault():
    data = request.get_json(silent=True) or {}
    user = _get_current_user(data)
    if not user:
        return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อน"}), 401
    market = get_live_gold_market()
    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            vault = _get_user_vault(conn, user["username"])
            return jsonify({"ok": True, "balance": user["balance"], "vault": vault, "market": market})
        finally:
            conn.close()


@app.route("/api/gold/buy", methods=["POST"])
def api_gold_buy():
    data = request.get_json(silent=True) or {}
    user = _get_current_user(data)
    if not user:
        return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนซื้อทอง"}), 401

    item = data.get("item") or {}
    label = str(item.get("label") or "").strip()
    unit = str(item.get("unit") or "").strip()
    purity = str(item.get("purity") or "96.5%").strip()
    stamp = str(item.get("stamp") or "NEXORA BULLION").strip()
    try:
        weight_val = float(item.get("weight"))
    except (TypeError, ValueError):
        weight_val = 0.0

    if not label or unit not in ("กรัม", "บาท") or weight_val <= 0 or weight_val > 100:
        return jsonify({"ok": False, "error": "ข้อมูลทองคำไม่ถูกต้อง"}), 400

    market = get_live_gold_market()
    baht_buy = float(market["baht_buy"])
    grams_per_baht = 15.244
    if unit == "บาท":
        price = round(baht_buy * weight_val, 2)
    else:
        price = max(1.0, round((baht_buy / grams_per_baht) * weight_val, 2))

    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            row = conn.execute("SELECT balance FROM users WHERE username = ?", (user["username"],)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "ไม่พบบัญชีผู้ใช้"}), 404
            bal = float(row[0] or 0.0)
            if bal < price:
                return jsonify({"ok": False, "error": f"ยอดเงินไม่เพียงพอ (ต้องใช้ {price:,.2f} บาท)"}), 400

            new_bal = round(bal - price, 2)
            serial_no = "NXG-" + secrets.token_hex(4).upper()
            now = time.time()
            conn.execute("UPDATE users SET balance = ? WHERE username = ?", (new_bal, user["username"]))
            conn.execute(
                "INSERT INTO gold_inventory (username, label, weight_val, unit, purity, stamp_code, serial_no, price, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user["username"], label, weight_val, unit, purity, stamp, serial_no, price, now)
            )
            conn.commit()
            vault = _get_user_vault(conn, user["username"])
            return jsonify({"ok": True, "balance": new_bal, "vault": vault, "market": market})
        finally:
            conn.close()


@app.route("/api/gold/sell", methods=["POST"])
def api_gold_sell():
    data = request.get_json(silent=True) or {}
    user = _get_current_user(data)
    if not user:
        return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบก่อนขายทอง"}), 401

    gold_id = data.get("goldId")
    if gold_id is None:
        return jsonify({"ok": False, "error": "ไม่ระบุรายการทอง"}), 400

    market = get_live_gold_market()
    baht_sell = float(market["baht_sell"])
    grams_per_baht = 15.244

    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            g_row = conn.execute(
                "SELECT id, weight_val, unit FROM gold_inventory WHERE id = ? AND username = ?",
                (gold_id, user["username"])
            ).fetchone()
            if not g_row:
                return jsonify({"ok": False, "error": "ไม่พบทองรายการนี้ในคลัง"}), 404

            w_val = float(g_row[1] or 0.0)
            u_str = str(g_row[2] or "กรัม")
            if u_str == "บาท":
                sell_amount = round(baht_sell * w_val, 2)
            else:
                sell_amount = max(1.0, round((baht_sell / grams_per_baht) * w_val, 2))

            u_row = conn.execute("SELECT balance FROM users WHERE username = ?", (user["username"],)).fetchone()
            cur_bal = float(u_row[0] or 0.0) if u_row else 0.0
            new_bal = round(cur_bal + sell_amount, 2)

            conn.execute("DELETE FROM gold_inventory WHERE id = ? AND username = ?", (gold_id, user["username"]))
            conn.execute("UPDATE users SET balance = ? WHERE username = ?", (new_bal, user["username"]))
            conn.commit()
            vault = _get_user_vault(conn, user["username"])
            return jsonify({"ok": True, "balance": new_bal, "soldAmount": sell_amount, "vault": vault, "market": market})
        finally:
            conn.close()


@app.route("/api/claim_points", methods=["POST"])
def api_claim_points():
    data = request.get_json(silent=True) or {}
    user = _get_current_user(data)
    if not user:
        return jsonify({"ok": False, "error": "กรุณาเข้าสู่ระบบ"}), 401

    try:
        pts = float(data.get("points") or 0)
    except (TypeError, ValueError):
        pts = 0.0

    if pts < 0 or pts > 10000:
        return jsonify({"ok": False, "error": "คะแนนไม่ถูกต้อง"}), 400

    earned_money = round((pts / 2.0) * 10000.0, 2)
    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            row = conn.execute("SELECT balance FROM users WHERE username = ?", (user["username"],)).fetchone()
            cur_bal = float(row[0] or 0.0) if row else 0.0
            new_bal = round(cur_bal + earned_money, 2)
            conn.execute("UPDATE users SET balance = ? WHERE username = ?", (new_bal, user["username"]))
            conn.commit()
            return jsonify({"ok": True, "earnedMoney": earned_money, "balance": new_bal})
        finally:
            conn.close()


@app.route("/api/admin/users", methods=["POST", "GET"])
def api_admin_users():
    data = request.get_json(silent=True) or {}
    user = _get_current_user(data)
    if not user or not user["is_admin"]:
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลระบบ (ADMIN) เท่านั้น"}), 403
    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            rows = conn.execute("SELECT username, display_name, balance, is_pro, is_admin FROM users ORDER BY id ASC").fetchall()
            users_list = [
                {
                    "username": r[0],
                    "display_name": r[1],
                    "balance": float(r[2] or 0.0),
                    "is_pro": bool(r[3]),
                    "is_admin": bool(r[4]),
                }
                for r in rows
            ]
            return jsonify({"ok": True, "users": users_list})
        finally:
            conn.close()


@app.route("/api/admin/spawn_money", methods=["POST"])
def api_admin_spawn_money():
    data = request.get_json(silent=True) or {}
    admin = _get_current_user(data)
    if not admin or not admin["is_admin"]:
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลระบบ (ADMIN) เท่านั้น"}), 403

    target = str(data.get("targetUsername") or "").strip().lower()
    try:
        amount = float(data.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0

    if not target or amount <= 0 or amount > 100_000_000_000:
        return jsonify({"ok": False, "error": "ระบุชื่อผู้ใช้และจำนวนเงินให้ถูกต้อง"}), 400

    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            row = conn.execute("SELECT balance FROM users WHERE username = ?", (target,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": f"ไม่พบผู้ใช้ @{target}"}), 404
            new_bal = round(float(row[0] or 0.0) + amount, 2)
            conn.execute("UPDATE users SET balance = ? WHERE username = ?", (new_bal, target))
            conn.commit()
            return jsonify({
                "ok": True,
                "targetBalance": new_bal,
                "message": f"เสกเงิน +{amount:,.2f} บาท ให้ @{target} สำเร็จ (ยอดใหม่: {new_bal:,.2f} บาท)"
            })
        finally:
            conn.close()


@app.route("/api/admin/transfer_money", methods=["POST"])
def api_admin_transfer_money():
    data = request.get_json(silent=True) or {}
    admin = _get_current_user(data)
    if not admin or not admin["is_admin"]:
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลระบบ (ADMIN) เท่านั้น"}), 403

    target = str(data.get("targetUsername") or "").strip().lower()
    try:
        amount = float(data.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0

    if not target or amount <= 0:
        return jsonify({"ok": False, "error": "ระบุชื่อผู้ใช้และจำนวนเงินให้ถูกต้อง"}), 400

    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            t_row = conn.execute("SELECT balance FROM users WHERE username = ?", (target,)).fetchone()
            if not t_row:
                return jsonify({"ok": False, "error": f"ไม่พบผู้ใช้ @{target}"}), 404
            a_row = conn.execute("SELECT balance FROM users WHERE username = ?", (admin["username"],)).fetchone()
            admin_bal = float(a_row[0] or 0.0) if a_row else 0.0
            if admin_bal < amount:
                return jsonify({"ok": False, "error": "ยอดเงินของแอดมินไม่เพียงพอสำหรับโอน"}), 400

            new_admin_bal = round(admin_bal - amount, 2)
            new_target_bal = round(float(t_row[0] or 0.0) + amount, 2)
            conn.execute("UPDATE users SET balance = ? WHERE username = ?", (new_admin_bal, admin["username"]))
            conn.execute("UPDATE users SET balance = ? WHERE username = ?", (new_target_bal, target))
            conn.commit()
            return jsonify({
                "ok": True,
                "adminBalance": new_admin_bal,
                "targetBalance": new_target_bal,
                "message": f"โอนเงิน {amount:,.2f} บาท ให้ @{target} สำเร็จ"
            })
        finally:
            conn.close()


@app.route("/api/admin/set_pro", methods=["POST"])
def api_admin_set_pro():
    data = request.get_json(silent=True) or {}
    admin = _get_current_user(data)
    if not admin or not admin["is_admin"]:
        return jsonify({"ok": False, "error": "เฉพาะผู้ดูแลระบบ (ADMIN) เท่านั้น"}), 403

    target = str(data.get("targetUsername") or "").strip().lower()
    password = str(data.get("password") or "")
    is_pro = 1 if data.get("isPro") else 0

    if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,20}", target):
        return jsonify({"ok": False, "error": "ชื่อผู้ใช้ต้องเป็น a-z, 0-9, _ หรือ - ความยาว 3-20 ตัว"}), 400

    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            row = conn.execute("SELECT id FROM users WHERE username = ?", (target,)).fetchone()
            if row:
                conn.execute("UPDATE users SET is_pro = ? WHERE username = ?", (is_pro, target))
                if password:
                    salt = secrets.token_hex(16)
                    pw_hash = _hash_password(password, salt)
                    conn.execute("UPDATE users SET salt = ?, password_hash = ? WHERE username = ?", (salt, pw_hash, target))
                conn.commit()
                status_txt = "เปิดใช้งานบัญชี PRO" if is_pro else "ถอดสถานะ PRO"
                return jsonify({"ok": True, "message": f"{status_txt} สำหรับ @{target} เรียบร้อยแล้ว"})
            else:
                if len(password) < 4:
                    return jsonify({"ok": False, "error": "หากสร้างบัญชีโปรใหม่ กรุณากรอกรหัสผ่านอย่างน้อย 4 ตัว"}), 400
                salt = secrets.token_hex(16)
                pw_hash = _hash_password(password, salt)
                conn.execute(
                    "INSERT INTO users (username, display_name, salt, password_hash, balance, is_pro, is_admin, created_at) VALUES (?, ?, ?, ?, 0.0, ?, 0, ?)",
                    (target, f"PRO {target}", salt, pw_hash, is_pro, time.time())
                )
                conn.commit()
                return jsonify({"ok": True, "message": f"สร้างบัญชี PRO ใหม่ @{target} สำเร็จแล้ว"})
        finally:
            conn.close()


@app.route("/api/register", methods=["POST"])
def api_register():
    return jsonify({"ok": False, "error": "สมัครไม่ได้ที่นี่: เปิดบัญชีธนาคารที่ /x/bank (ชื่อภาษาอังกฤษ/ตัวเลข 3-20 ตัว) แล้วใช้ชื่อและรหัสเดียวกันเข้าเกม"}), 400
    data = request.get_json(silent=True) or {}
    username = str(data.get("username") or "").strip().lower()
    display_name = str(data.get("display_name") or "").strip()
    password = str(data.get("password") or "")

    if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,20}", username):
        return jsonify({"ok": False, "error": "ชื่อผู้ใช้ต้องเป็นตัวอักษรภาษาอังกฤษหรือตัวเลข 3-20 ตัว"}), 400
    if len(display_name) < 2 or len(display_name) > 24:
        return jsonify({"ok": False, "error": "ชื่อที่แสดงต้องยาว 2-24 ตัวอักษร"}), 400
    if len(password) < 4:
        return jsonify({"ok": False, "error": "รหัสผ่านต้องมีอย่างน้อย 4 ตัวอักษร"}), 400

    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            exists = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
            if exists:
                return jsonify({"ok": False, "error": "ชื่อผู้ใช้นี้ถูกใช้งานแล้ว"}), 400
            salt = secrets.token_hex(16)
            pw_hash = _hash_password(password, salt)
            conn.execute(
                "INSERT INTO users (username, display_name, salt, password_hash, balance, is_pro, is_admin, created_at) VALUES (?, ?, ?, ?, 0.0, 0, 0, ?)",
                (username, display_name, salt, pw_hash, time.time())
            )
            conn.commit()
            token = secrets.token_urlsafe(32)
            SESSIONS[token] = {"username": username, "created": time.time()}
            return jsonify({
                "ok": True,
                "token": token,
                "user": {"username": username, "display_name": display_name, "balance": 0.0, "is_pro": False, "is_admin": False, "vault": []},
                "market": get_live_gold_market(),
            })
        finally:
            conn.close()


@app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username") or "").strip().lower()
    password = str(data.get("password") or "")
    if username == ADMIN_USER.lower():
        if not XADMIN_OK(password): return jsonify({"ok": False, "error": "รหัสผ่านไม่ถูกต้อง"}), 401
        password = ADMIN_PASS
    elif not XBANK_AUTH(username, password):
        return jsonify({"ok": False, "error": "ไม่พบบัญชีธนาคาร หรือชื่อ/รหัสไม่ถูกต้อง (เปิดบัญชีได้ที่ /x/bank)"}), 401

    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            row = conn.execute(
                "SELECT username, display_name, salt, password_hash, balance, is_pro, is_admin FROM users WHERE username = ?",
                (username,)
            ).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "ไม่พบชื่อผู้ใช้นี้"}), 401
            calc_hash = _hash_password(password, row[2])
            if not secrets.compare_digest(calc_hash, row[3]):
                return jsonify({"ok": False, "error": "รหัสผ่านไม่ถูกต้อง"}), 401
            token = secrets.token_urlsafe(32)
            SESSIONS[token] = {"username": row[0], "created": time.time()}
            vault = _get_user_vault(conn, row[0])
            return jsonify({
                "ok": True,
                "token": token,
                "user": {
                    "username": row[0],
                    "display_name": row[1],
                    "balance": float(row[4] or 0.0),
                    "is_pro": bool(row[5]),
                    "is_admin": bool(row[6]),
                    "vault": vault,
                },
                "market": get_live_gold_market(),
            })
        finally:
            conn.close()


@app.route("/api/me", methods=["POST", "GET"])
def api_me():
    data = request.get_json(silent=True) or {}
    user = _get_current_user(data)
    if not user:
        return jsonify({"ok": False}), 401
    with DB_LOCK:
        conn = sqlite3.connect(DB_PATH)
        try:
            user["vault"] = _get_user_vault(conn, user["username"])
        finally:
            conn.close()
    return jsonify({"ok": True, "user": user, "market": get_live_gold_market()})


@app.route("/api/logout", methods=["POST"])
def api_logout():
    data = request.get_json(silent=True) or {}
    token = data.get("token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
    with DB_LOCK:
        if token and token in SESSIONS:
            del SESSIONS[token]
    return jsonify({"ok": True})


@app.route("/api/create", methods=["POST"])
def api_create():
    data = request.get_json(silent=True) or {}
    user = _get_current_user(data)
    pid = data.get("playerId", "anon")
    display_name = (user["display_name"] if user else str(data.get("displayName") or "ผู้เล่น 1")).strip() or "ผู้เล่น 1"
    gtype = data.get("gameType", "snooker")
    if gtype not in ("snooker", "chess", "checkers"):
        gtype = "snooker"
    r = data.get("rule", "6")
    if r not in ("15", "6", "practice"):
        r = "6"
    now = time.time()
    with ROOMS_LOCK:
        _cleanup_expired_rooms(now)
        code = generate_room_code()
        board_init = create_initial_chess_board() if gtype == "chess" else (create_initial_checkers_board() if gtype == "checkers" else [])
        ROOMS[code] = {
            "code": code,
            "gameType": gtype,
            "status": "waiting",
            "mode": "online",
            "aiDifficulty": "medium",
            "rule": r,
            "players": [pid],
            "playerNames": [display_name, "ผู้เล่น 2"],
            "balls": create_initial_rack(r),
            "scores": [0, 0],
            "turn": 0,
            "onRed": True,
            "targetColor": "red",
            "stats": {"shots": 0, "pots": 0, "fouls": 0},
            "board": board_init,
            "boardTurn": 0,
            "boardLastMove": None,
            "boardCaptured": [[], []],
            "boardWinner": None,
            "boardMustContinue": None,
            "message": "พร้อมเริ่มเกม!",
            "version": 1,
            "shotSeq": 0,
            "lastShot": None,
            "remoteAim": None,
            "messages": [],
            "chatSeq": 0,
            "created": now,
            "updated": now,
        }
        return jsonify({"ok": True, "code": code, "room": ROOMS[code]})


@app.route("/api/join", methods=["POST"])
def api_join():
    data = request.get_json(silent=True) or {}
    user = _get_current_user(data)
    code = str(data.get("code", "")).strip().upper()
    pid = data.get("playerId", "anon")
    display_name = (user["display_name"] if user else str(data.get("displayName") or "ผู้เล่น 2")).strip() or "ผู้เล่น 2"
    now = time.time()
    with ROOMS_LOCK:
        _cleanup_expired_rooms(now)
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้องรหัสนี้ (หรือห้องหมดอายุแล้ว)"}), 404
        if pid not in room["players"]:
            if len(room["players"]) >= 2:
                return jsonify({"ok": False, "error": "ห้องนี้ผู้เล่นครบ 2 คนแล้ว"}), 400
            room["players"].append(pid)
            if len(room["playerNames"]) < 2:
                room["playerNames"].append(display_name)
            else:
                room["playerNames"][1] = display_name
        room["status"] = "playing"
        room["updated"] = now
        return jsonify({"ok": True, "room": room})


@app.route("/api/start_ai", methods=["POST"])
def api_start_ai():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    diff = data.get("difficulty", "medium")
    if diff not in ("easy", "medium", "hard"):
        diff = "medium"
    now = time.time()
    with ROOMS_LOCK:
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้อง"}), 404
        room["mode"] = "ai"
        room["aiDifficulty"] = diff
        room["status"] = "playing"
        if len(room["playerNames"]) < 2:
            room["playerNames"].append("AI")
        else:
            room["playerNames"][1] = "AI"
        room["version"] += 1
        room["updated"] = now
        return jsonify({"ok": True, "room": room})


@app.route("/api/start_game", methods=["POST"])
def api_start_game():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    now = time.time()
    with ROOMS_LOCK:
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้อง"}), 404
        room["status"] = "playing"
        room["version"] += 1
        room["updated"] = now
        return jsonify({"ok": True, "room": room})


@app.route("/api/sync", methods=["POST"])
def api_sync():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    pid = data.get("playerId", "")
    last_chat_id = int(data.get("lastChatId") or 0)
    aim = data.get("aim")
    now = time.time()
    with ROOMS_LOCK:
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้อง"}), 404
        room["updated"] = now
        if aim and isinstance(aim, dict) and "x" in aim and "y" in aim:
            if room["players"] and room["players"][0] == pid:
                room["remoteAim"] = {"from": 0, "x": aim["x"], "y": aim["y"]}
            elif len(room["players"]) > 1 and room["players"][1] == pid:
                room["remoteAim"] = {"from": 1, "x": aim["x"], "y": aim["y"]}
        new_msgs = [m for m in room.get("messages", []) if m["id"] > last_chat_id]
        return jsonify({"ok": True, "room": room, "newMessages": new_msgs})


@app.route("/api/chat_send", methods=["POST"])
def api_chat_send():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    sender_id = str(data.get("senderId") or "")
    sender_name = str(data.get("senderName") or "ผู้เล่น").strip()[:24]
    text = str(data.get("text") or "").strip()[:300]
    image = data.get("image")
    if image and (not isinstance(image, str) or not image.startswith("data:image/") or len(image) > 1_100_000):
        image = None
    if not text and not image:
        return jsonify({"ok": False, "error": "ข้อความว่างเปล่า"}), 400
    now = time.time()
    with ROOMS_LOCK:
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้อง"}), 404
        room["chatSeq"] = room.get("chatSeq", 0) + 1
        msg = {
            "id": room["chatSeq"],
            "senderId": sender_id,
            "senderName": sender_name,
            "text": text,
            "image": image,
            "time": time.strftime("%H:%M", time.localtime(now)),
        }
        room.setdefault("messages", []).append(msg)
        if len(room["messages"]) > 60:
            room["messages"] = room["messages"][-60:]
        room["updated"] = now
        return jsonify({"ok": True, "msg": msg})


@app.route("/api/shoot", methods=["POST"])
def api_shoot():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    now = time.time()
    with ROOMS_LOCK:
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้อง"}), 404
        room["shotSeq"] = int(data.get("shotSeq") or (room["shotSeq"] + 1))
        room["lastShot"] = data.get("shot")
        room["updated"] = now
        return jsonify({"ok": True, "shotSeq": room["shotSeq"]})


@app.route("/api/update", methods=["POST"])
def api_update():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    now = time.time()
    with ROOMS_LOCK:
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้อง"}), 404
        inc_ver = int(data.get("version") or (room["version"] + 1))
        if inc_ver > room["version"]:
            room["version"] = inc_ver
        if "balls" in data:
            room["balls"] = data["balls"]
        if "scores" in data:
            room["scores"] = data["scores"]
        if "turn" in data:
            room["turn"] = data["turn"]
        if "onRed" in data:
            room["onRed"] = data["onRed"]
        if "targetColor" in data:
            room["targetColor"] = data["targetColor"]
        if "stats" in data:
            room["stats"] = data["stats"]
        if "message" in data:
            room["message"] = data["message"]
        room["updated"] = now
        return jsonify({"ok": True, "version": room["version"]})


@app.route("/api/reset", methods=["POST"])
def api_reset():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    now = time.time()
    with ROOMS_LOCK:
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้อง"}), 404
        r = room.get("rule", "6")
        room["balls"] = create_initial_rack(r)
        room["scores"] = [0, 0]
        room["turn"] = 0
        room["onRed"] = True
        room["targetColor"] = "red"
        room["stats"] = {"shots": 0, "pots": 0, "fouls": 0}
        room["message"] = "จัดลูกใหม่เรียบร้อยแล้ว"
        room["lastShot"] = None
        room["version"] += 1
        room["updated"] = now
        return jsonify({"ok": True, "room": room})


@app.route("/api/board/move", methods=["POST"])
def api_board_move():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    now = time.time()
    with ROOMS_LOCK:
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้อง"}), 404
        inc_ver = int(data.get("version") or (room["version"] + 1))
        if inc_ver > room["version"]:
            room["version"] = inc_ver
        if "board" in data:
            room["board"] = data["board"]
        if "boardTurn" in data:
            room["boardTurn"] = data["boardTurn"]
        if "boardLastMove" in data:
            room["boardLastMove"] = data["boardLastMove"]
        if "boardCaptured" in data:
            room["boardCaptured"] = data["boardCaptured"]
        if "boardWinner" in data:
            room["boardWinner"] = data["boardWinner"]
        if "boardMustContinue" in data:
            room["boardMustContinue"] = data["boardMustContinue"]
        if "message" in data:
            room["message"] = data["message"]
        room["updated"] = now
        return jsonify({"ok": True, "version": room["version"]})


@app.route("/api/board/reset", methods=["POST"])
def api_board_reset():
    data = request.get_json(silent=True) or {}
    code = str(data.get("code", "")).strip().upper()
    now = time.time()
    with ROOMS_LOCK:
        room = ROOMS.get(code)
        if not room:
            return jsonify({"ok": False, "error": "ไม่พบห้อง"}), 404
        gtype = room.get("gameType", "chess")
        room["board"] = create_initial_chess_board() if gtype == "chess" else create_initial_checkers_board()
        room["boardTurn"] = 0
        room["boardLastMove"] = None
        room["boardCaptured"] = [[], []]
        room["boardWinner"] = None
        room["boardMustContinue"] = None
        room["message"] = "เริ่มกระดานใหม่เรียบร้อยแล้ว"
        room["version"] += 1
        room["updated"] = now
        return jsonify({"ok": True, "room": room})


'''
x_game = types.ModuleType('nexora_game')
x_game.XADMIN_OK = lambda pw: x_admin_ok(pw)
x_game.XBANK_AUTH = lambda u, pw: x_game_auth(u, pw)
exec(compile(GAME_SOURCE, 'nexora_game', 'exec'), x_game.__dict__)

X_CH = {"sim":"🗺️ แมพพระ (จำลองวัด)","game":"🎮 เกมนอก","x/bank":"ธนาคาร","x/council":"มหาเถรสมาคม (เข้าระบบ)","council":"ทะเบียนมหาเถรสมาคม",
 "temples":"ทะเบียนพระ","monks":"บริการพระสงฆ์","ordination":"ขอบวช","education":"การศึกษา","prayers":"บทสวด","laws":"กฎหมายสงฆ์",
 "board":"กระดาน","chat":"แชต","social":"โซเชียล/วิดีโอ","store":"ตลาด/ร้านค้า","lottery":"สลาก","funeral":"งานศพ","invitation":"นิมนต์",
 "complaint":"ร้องเรียน","blessing":"พร","suggestion":"ข้อเสนอแนะ","announcements":"ประกาศ","death-report":"แจ้งมรณภาพ"}
x_q("CREATE TABLE IF NOT EXISTS x_ch(k TEXT PRIMARY KEY, open INTEGER)")
for _k in X_CH: x_q("INSERT OR IGNORE INTO x_ch VALUES(?,?)", (_k, 0 if _k == "sim" else 1))

def x_open(k):
    return bool(x_q("SELECT open FROM x_ch WHERE k=?", (k,))[0]["open"])

@app.before_request
def x_gate():
    if session.get("role") == "admin": return None
    p = request.path.strip("/") + "/"
    for k in X_CH:
        if p.startswith(k + "/") and not x_open(k):
            return x_page("ช่องนี้ปิดอยู่", "<section>ผู้ดูแลยังไม่เปิดให้ใช้งาน</section>"), 403

def x_game_gate():
    with app.app_context():
        if not x_open("game") or not site_state()["site_enabled"]:
            return "<meta charset=utf-8><h2>เกมนอกยังไม่เปิดให้เล่น</h2><a href='/'>กลับหน้าแรก</a>", 403
x_game.app.before_request(x_game_gate)

@wat_sim.app.before_request
def x_sim_gate():
    with app.app_context():
        if not x_open("sim") or not site_state()["site_enabled"]:
            return "<meta charset=utf-8><h2>แมพพระยังไม่เปิดให้เล่น</h2><a href='/'>กลับหน้าแรก</a>", 403

app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {"/sim": wat_sim.app, "/game": x_game.app})

@app.route("/x/channels", methods=["GET", "POST"])
@admin_required
def x_channels():
    if request.method == "POST":
        require_csrf(); k = request.form.get("k")
        if k in X_CH: x_q("UPDATE x_ch SET open=1-open WHERE k=?", (k,))
        return redirect(url_for("admin" if k == "sim" else "x_channels"))
    return x_page("จัดการช่อง", """{% for k,v in ch.items() %}<section><form method=post><input type=hidden name=_csrf value="{{csrf_token()}}"><input type=hidden name=k value="{{k}}">{{v}} : {{'เปิดอยู่' if st[k] else 'ปิดอยู่'}}<button>{{'กดเพื่อปิด' if st[k] else 'กดเพื่ออนุญาต'}}</button></form></section>{% endfor %}""",
        ch=X_CH, st={r["k"]: r["open"] for r in x_q("SELECT * FROM x_ch")})

# ===================== รหัสเดียว / กันส่งซ้ำ / ตำแหน่ง / ประวัติ / สำรอง / ใบประกาศ =====================
import zipfile, tempfile, hashlib, io
from flask import send_file
class _XAdmin:
    def __eq__(self, o): return isinstance(o, tuple) and o[0] == ADMIN_USER and isinstance(o[1], str) and x_admin_ok(o[1])
wat_sim.ADMIN = _XAdmin()
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 ** 3
for _s in ("CREATE TABLE IF NOT EXISTS x_ban(ip TEXT PRIMARY KEY, reason TEXT, at TEXT)",
           "CREATE TABLE IF NOT EXISTS x_sig(ip TEXT, sig TEXT, n INTEGER, PRIMARY KEY(ip,sig))",
           "CREATE TABLE IF NOT EXISTS x_pos(id INTEGER PRIMARY KEY, name TEXT, title TEXT)"):
    x_q(_s)

@app.before_request
def x_antispam():
    if session.get("role") == "admin" or request.path.startswith("/admin"): return None
    ip = request.remote_addr or "?"
    if x_q("SELECT 1 FROM x_ban WHERE ip=?", (ip,)):
        return x_page("ถูกระงับการใช้งาน", "<section>ส่งข้อมูลซ้ำเกินกำหนด กรุณาติดต่อผู้ดูแล</section>"), 403
    if request.method != "POST" or request.path.startswith(("/x/", "/chat", "/social", "/store", "/sim")) or "login" in request.path: return None
    vals = sorted((k, v.strip()) for k, v in request.form.items(multi=True) if k not in ("_csrf", "action", "id") and "pass" not in k and v.strip())
    if len(vals) < 2: return None
    sig = hashlib.sha256(repr((request.path, vals)).encode()).hexdigest()
    x_q("INSERT INTO x_sig VALUES(?,?,1) ON CONFLICT(ip,sig) DO UPDATE SET n=n+1", (ip, sig))
    if x_q("SELECT n FROM x_sig WHERE ip=? AND sig=?", (ip, sig))[0]["n"] > 3:
        why = f"ส่งแบบฟอร์มข้อมูลเดิมซ้ำเกิน 3 ครั้ง ที่หน้า {request.path}"
        x_q("INSERT OR REPLACE INTO x_ban VALUES(?,?,?)", (ip, why, now()))
        notify_admin("ban", "แบนอัตโนมัติ", f"IP {ip}: {why}", ip)
        return x_page("ถูกระงับการใช้งาน", "<section>{{why}}</section>", why=why), 403

H = '<input type=hidden name=_csrf value="{{csrf_token()}}">'

@app.route("/x/bans", methods=["GET", "POST"])
@admin_required
def x_bans():
    if request.method == "POST":
        require_csrf(); ip = request.form.get("ip")
        x_q("DELETE FROM x_ban WHERE ip=?", (ip,)); x_q("DELETE FROM x_sig WHERE ip=?", (ip,))
        return redirect(url_for("x_bans"))
    return x_page("รายการแบน", "{% for r in rows %}<section><b>{{r.ip}}</b><br>{{r.reason}}<br>{{r.at}}<form method=post>" + H + "<input type=hidden name=ip value='{{r.ip}}'><button>ปลดแบน</button></form></section>{% else %}<section>ไม่มีรายการ</section>{% endfor %}", rows=x_q("SELECT * FROM x_ban"))

@app.route("/x/positions", methods=["GET", "POST"])
@admin_required
def x_positions():
    f = request.form
    if request.method == "POST":
        require_csrf()
        if f.get("del"): x_q("DELETE FROM x_pos WHERE id=?", (f["del"],))
        else:
            for t in f.get("titles", "").splitlines():
                if f.get("name") and t.strip(): x_q("INSERT INTO x_pos(name,title) VALUES(?,?)", (f["name"], t.strip()[:100]))
        return redirect(url_for("x_positions"))
    return x_page("ตำแหน่งพระ", "<section><form method=post>" + H + "<select name=name>{% for m in monks %}<option>{{m.name}}</option>{% endfor %}</select><textarea name=titles rows=5 placeholder='ใส่ได้หลายตำแหน่ง บรรทัดละ 1 ตำแหน่ง' required></textarea><button>เพิ่มตำแหน่ง</button></form></section>{% for r in rows %}<section>{{r.name}} : {{r.title}}<form method=post>" + H + "<button name=del value='{{r.id}}'>ลบ</button></form></section>{% endfor %}",
        monks=x_q("SELECT DISTINCT name FROM temples ORDER BY name"), rows=x_q("SELECT * FROM x_pos ORDER BY name"))

X_HIST = {"ordination_requests":"คำขอบวช","study_applications":"สมัครเรียน","preceptor_applications":"สมัครอุปัชฌาย์","salary_requests":"เงินเดือน","promotion_requests":"สมณศักดิ์","defrock_requests":"ลาสิกขา","temple_delete_requests":"ขอลบทะเบียน","transfer_requests":"ย้ายวัด","activity_submissions":"กิจกรรม","contact_requests":"ติดต่อ","invitations":"นิมนต์","complaints":"ร้องเรียน","death_requests":"มรณภาพ","suggestions":"ข้อเสนอแนะ","audit_logs":"ประวัติใช้งาน","admin_notifications":"แจ้งเตือน","x_tx":"ธุรกรรมธนาคาร"}

@app.route("/x/history", methods=["GET", "POST"])
@admin_required
def x_history():
    t = request.values.get("t", "audit_logs")
    if t not in X_HIST: abort(400)
    if request.method == "POST":
        require_csrf()
        if request.form.get("rid") == "all": x_q(f"DELETE FROM {t}")
        else: x_q(f"DELETE FROM {t} WHERE rowid=?", (request.form.get("rid"),))
        return redirect(url_for("x_history", t=t))
    rows = [dict(r) for r in x_q(f"SELECT rowid AS rid,* FROM {t} ORDER BY rowid DESC LIMIT 200")]
    return x_page("ประวัติและคำขอ", "<section>{% for k,v in h.items() %}<a href='?t={{k}}'>{{v}}</a> | {% endfor %}</section><h2>{{h[tb]}}</h2>{% for r in rows %}<section>{% for k,v in r.items() if k!='rid' and 'pass' not in k %}<div>{{k}}: {{v}}</div>{% endfor %}<form method=post onsubmit=\"return confirm('ลบรายการนี้?')\">" + H + "<input type=hidden name=t value='{{tb}}'><button name=rid value='{{r.rid}}'>ลบ</button></form></section>{% else %}<section>ไม่มีข้อมูล</section>{% endfor %}<form method=post onsubmit=\"return confirm('ลบทั้งหมดในหมวดนี้?')\">" + H + "<input type=hidden name=t value='{{tb}}'><button name=rid value=all>ลบทั้งหมดในหมวดนี้</button></form>", h=X_HIST, tb=t, rows=rows)

@app.route("/x/backup", methods=["GET", "POST"])
@admin_required
def x_backup():
    dirs = {"uploads": str(UPLOAD_DIR), "x_uploads": X_DIR}
    if request.method == "POST":
        require_csrf()
        if not x_admin_ok(request.form.get("adminpw", "")):
            flash("รหัสแอดมินไม่ถูกต้อง"); return redirect(url_for("x_backup"))
        with tempfile.TemporaryDirectory() as tmp:
            snap = os.path.join(tmp, "data.db")
            if request.form.get("do") == "down":
                a, b = db(), sqlite3.connect(snap); a.backup(b); a.close(); b.close()
                out = io.BytesIO()
                with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
                    z.write(snap, "data.db")
                    for tag, d in dirs.items():
                        for root, _, files in os.walk(d):
                            for n in files:
                                full = os.path.join(root, n); z.write(full, tag + "/" + os.path.relpath(full, d).replace(os.sep, "/"))
                out.seek(0)
                return send_file(out, as_attachment=True, download_name="backup_" + now()[:10] + ".zip", mimetype="application/zip")
            try:
                with zipfile.ZipFile(request.files["file"]) as z:
                    open(snap, "wb").write(z.read("data.db"))
                    src = sqlite3.connect(snap)
                    if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise ValueError
                    schema = x_q("SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
                    backup_database()
                    dst = db(); src.backup(dst); src.close(); dst.close()
                    for r in schema: x_q(r["sql"].replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1).replace("IF NOT EXISTS IF NOT EXISTS", "IF NOT EXISTS"))
                    x_migrate(); x_q("INSERT OR IGNORE INTO x_meet VALUES(1,0,0,'')"); x_q("INSERT OR IGNORE INTO x_web VALUES(1,'พระสงฆ์สมไอซ์',0,'')")
                    for k in X_CH: x_q("INSERT OR IGNORE INTO x_ch VALUES(?,?)", (k, 0 if k == "sim" else 1))
                    for n in z.namelist():
                        tag, _, rel = n.partition("/")
                        if tag in dirs and rel and not n.endswith("/") and ".." not in rel.split("/") and not os.path.isabs(rel) and ":" not in rel:
                            dest = os.path.join(dirs[tag], rel); os.makedirs(os.path.dirname(dest), exist_ok=True); open(dest, "wb").write(z.read(n))
                flash("กู้คืนข้อมูลเรียบร้อย")
            except Exception:
                flash("ไฟล์สำรองไม่ถูกต้องหรือกู้คืนไม่สำเร็จ")
        return redirect(url_for("x_backup"))
    return x_page("สำรองและกู้คืน", "<section><form method=post>" + H + "<input type=password name=adminpw placeholder='รหัสแอดมิน' required><button name=do value=down>ดาวน์โหลดไฟล์สำรอง</button></form></section><section><form method=post enctype=multipart/form-data onsubmit=\"return confirm('ข้อมูลปัจจุบันจะถูกแทนด้วยข้อมูลในไฟล์ ยืนยัน?')\">" + H + "<input type=file name=file accept=.zip required><input type=password name=adminpw placeholder='รหัสแอดมิน' required><button name=do value=up>กู้คืนจากไฟล์</button></form></section>")

@app.get("/x/cert")
def x_cert():
    if not x_who()[1]: abort(403)
    return x_page("ใบประกาศนียบัตร", """<button onclick="pick('n')">ทำใบประกาศนียบัตรนักธรรม</button><button onclick="pick('p')">ทำใบประกาศนียบัตรเปรียญธรรม</button>
<section id=box hidden><input id=nm placeholder="ชื่อ / ฉายา ผู้สอบได้"><select id=lv></select><input id=wat placeholder="วัด"><input id=sch placeholder="คณะ / สำนักเรียน"><label>วันที่สอบได้<input id=dt type=date></label><button onclick="draw()">สร้าง</button></section>
<canvas id=cv width=1600 height=1130 style="width:100%" hidden></canvas><button id=dl hidden onclick="save()">ดาวน์โหลด</button>
<script>let T;const $=i=>document.getElementById(i),org={{org|tojson}};
function pick(t){T=t;$('box').hidden=false;$('cv').hidden=$('dl').hidden=true;$('lv').innerHTML=(t=='n'?['นักธรรมชั้นตรี','นักธรรมชั้นโท','นักธรรมชั้นเอก']:[3,4,5,6,7,8,9].map(n=>'เปรียญธรรม '+n+' ประโยค')).map(x=>'<option>'+x+'</option>').join('')}
function draw(){if(!$('nm').value||!$('dt').value)return alert('กรอกชื่อและวันที่');const c=$('cv').getContext('2d'),W=1600,H=1130;c.fillStyle='#fdf8e8';c.fillRect(0,0,W,H);
[[30,16,'#9a7417'],[62,4,'#7a1f1f'],[78,2,'#9a7417']].forEach(([m,w,k])=>{c.strokeStyle=k;c.lineWidth=w;c.strokeRect(m,m,W-2*m,H-2*m)});
c.textAlign='center';const t=(s,y,z,k='#2a1a0e',x=800)=>{c.fillStyle=k;c.font=z+"px 'TH Sarabun New',Sarabun,serif";c.fillText(s,x,y,1350)};
t('☸',210,130,'#9a7417');t('ประกาศนียบัตร'+(T=='n'?'นักธรรม':'เปรียญธรรม'),320,82,'#7a1f1f');t(org,390,44);t('ให้ไว้เพื่อแสดงว่า',480,42);t($('nm').value,570,72,'#1d2a6b');t('วัด '+($('wat').value||'-')+'   สำนักเรียน '+($('sch').value||'-'),645,42);t('สอบได้ '+$('lv').value,735,62,'#7a1f1f');
t('เมื่อ '+new Date($('dt').value).toLocaleDateString('th-TH',{day:'numeric',month:'long',year:'numeric'}),805,42);t('ขอให้เจริญงอกงามไพบูลย์ในพระธรรมวินัยสืบไป',875,38);
for(const [x,r] of [[430,'เจ้าสำนักเรียน'],[1170,'ผู้รับรอง']]){t('..........................................',975,36,'#2a1a0e',x);t(r,1025,36,'#2a1a0e',x)}
t('เอกสารภายในระบบเว็บไซต์ ไม่ใช่เอกสารราชการ',1085,24,'#776');$('cv').hidden=$('dl').hidden=false}
function save(){$('cv').toBlob(async b=>{const f=new File([b],'certificate.png',{type:'image/png'});if(navigator.canShare&&navigator.canShare({files:[f]})){try{await navigator.share({files:[f]})}catch(e){}return}const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download=f.name;a.click()})}</script>""", org=x_q("SELECT name FROM x_web")[0]["name"])

# ===================== วันที่แบบพิมพ์ / รีเซ็ตเว็บ / เข้าสู่ระบบเจ้าอาวาสในแมพ =====================
import time
X_DATE_JS = """<script>(()=>{const M='มกราคม กุมภาพันธ์ มีนาคม เมษายน พฤษภาคม มิถุนายน กรกฎาคม สิงหาคม กันยายน ตุลาคม พฤศจิกายน ธันวาคม'.split(' ');
const parse=v=>{v=v.trim().replace(/[๐-๙]/g,d=>'๐๑๒๓๔๕๖๗๘๙'.indexOf(d));let m=v.match(/^(\\d{1,2})[\\/\\-. ](\\d{1,2})[\\/\\-. ](\\d{2}|\\d{4})$/),d,mo,y;if(m)[d,mo,y]=[+m[1],+m[2],+m[3]];else{m=v.match(/^(\\d{1,2})\\s*(\\S+)\\s+(\\d{4})$/);if(!m||!M.includes(m[2]))return null;[d,mo,y]=[+m[1],M.indexOf(m[2])+1,+m[3]]}if(y<100)y+=2500;if(y>=2400)y-=543;const t=new Date(Date.UTC(y,mo-1,d));return t.getUTCDate()==d&&t.getUTCMonth()==mo-1?t.toISOString().slice(0,10):null};
const full=i=>{const[y,m,d]=i.split('-').map(Number);return d+' '+M[m-1]+' '+(y+543)};
document.querySelectorAll('input[type=date],input[name*=date][type=text],input[name*=date]:not([type])').forEach(h=>{const v=document.createElement('input');v.type='text';v.className=h.className;v.placeholder='พิมพ์ เช่น 11/9/69';v.required=h.required;const old=h.value;h.type='hidden';h.required=false;h.after(v);if(/^\\d{4}-\\d\\d-\\d\\d$/.test(old))v.value=full(old);else v.value=old;
v.oninput=()=>{const r=parse(v.value);h.value=r||'';v.setCustomValidity(v.value&&!r?'วันที่ไม่ถูกต้อง พิมพ์ วัน/เดือน/ปี เช่น 11/9/69':'')};v.onchange=()=>{if(h.value)v.value=full(h.value);else if(v.value)v.reportValidity()}})})()</script>"""

@app.after_request
def x_dates(resp):
    if resp.mimetype == "text/html" and not resp.direct_passthrough and resp.status_code < 300:
        h = resp.get_data(as_text=True)
        resp.set_data(h.replace("</body>", X_DATE_JS + "</body>") if "</body>" in h else h.replace("</main></html>", X_DATE_JS + "</main></html>"))
    return resp

@app.route("/x/reset", methods=["GET", "POST"])
@admin_required
def x_reset():
    if request.method == "POST":
        require_csrf(); f = request.form
        if not x_admin_ok(f.get("pw1", "")) or f.get("pw1") != f.get("pw2"):
            flash("รหัสแอดมินไม่ถูกต้อง ไม่มีข้อมูลถูกลบ"); return redirect(url_for("x_reset"))
        keep = x_q("SELECT v FROM x_cfg WHERE k='adminpw'")
        c = sqlite3.connect(DB_PATH)
        schema = [r[0] for r in c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall():
            c.execute(f'DROP TABLE IF EXISTS "{t}"')
        c.commit(); c.close()
        for d in (str(UPLOAD_DIR), X_DIR, str(BACKUP_DIR)):
            shutil.rmtree(d, ignore_errors=True); os.makedirs(d, exist_ok=True)
        init_db(); migrate_security_columns(); init_extended_db(); seed_board()
        for q in schema: x_q(q.replace("CREATE TABLE ", "CREATE TABLE IF NOT EXISTS ", 1).replace("IF NOT EXISTS IF NOT EXISTS", "IF NOT EXISTS"))
        x_migrate(); x_q("INSERT OR IGNORE INTO x_meet VALUES(1,0,0,'')"); x_q("INSERT OR IGNORE INTO x_web VALUES(1,'พระสงฆ์สมไอซ์',0,'')")
        for k in X_CH: x_q("INSERT OR IGNORE INTO x_ch VALUES(?,?)", (k, 0 if k == "sim" else 1))
        for r in keep: x_q("INSERT OR REPLACE INTO x_cfg VALUES('adminpw',?)", (r["v"],))
        with wat_sim.L:
            wat_sim.S.clear(); wat_sim.S.update(json.loads(X_SIM0[0]))
        session.clear(); session["role"] = "admin"
        flash("รีเซ็ตเว็บแล้ว เริ่มกรอกข้อมูลใหม่ได้"); return redirect(url_for("admin"))
    return x_page("รีเซ็ตเว็บ", "<section>⚠️ ข้อมูล ไฟล์อัปโหลด และไฟล์สำรองในเครื่องจะถูกลบถาวร ควร <a href='/x/backup'>ดาวน์โหลดไฟล์สำรอง</a> ก่อน</section><section><form method=post onsubmit=\"return confirm('กดตกลงเพื่อลบข้อมูลทั้งหมด')\">" + H + "<input type=password name=pw1 placeholder='รหัสแอดมิน' required><input type=password name=pw2 placeholder='ยืนยันรหัสแอดมินอีกครั้ง' required><button style='background:#9a3c32'>รีเซ็ตเว็บ</button></form></section>")

import json
X_SIM0 = [json.dumps(wat_sim.S, ensure_ascii=False)]

@wat_sim.app.post("/api/abbot")
def x_abbot():
    d = request.get_json(silent=True) or {}
    u, pw = str(d.get("u", "")).strip(), str(d.get("p", ""))
    rows = x_q("SELECT password_hash h FROM temple_admins WHERE username=?", (u,))
    ok = any(_check(r["h"], pw) for r in rows) or any(_check(r["pw"], pw) for r in x_q("SELECT pw FROM x_members WHERE name=?", (u,)) if r["pw"])
    if ok: session["ab"] = 1
    return jsonify(ok=int(ok))

X_ABBOT = """<button id=abb style="position:fixed;top:8px;left:8px;z-index:9999;padding:8px 12px;border-radius:99px">เข้าสู่ระบบเจ้าอาวาส</button>
<div id=abf style="display:none;position:fixed;top:52px;left:8px;z-index:9999;background:#fff;color:#222;padding:12px;border-radius:12px"><input id=abu placeholder="ชื่อผู้ใช้"><br><input id=abp type=password placeholder="รหัส"><br><button id=abg>ตกลง</button></div>
<script>abb.onclick=()=>abf.style.display=abf.style.display=='none'?'block':'none';abg.onclick=async()=>{const r=await(await fetch('/sim/api/abbot',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({u:abu.value,p:abp.value})})).json();if(r.ok)location.reload();else alert('ชื่อหรือรหัสไม่ถูกต้อง')}</script>"""

@wat_sim.app.after_request
def x_abbot_ui(resp):
    if request.path == "/" and resp.mimetype == "text/html":
        resp.set_data(resp.get_data(as_text=True).replace("</body>", X_ABBOT + "</body>"))
    return resp

# ===================== ระบบรหัสผ่าน: เปลี่ยนรหัส + ตรวจรหัสง่าย =====================
import re
x_q("CREATE TABLE IF NOT EXISTS x_cfg(k TEXT PRIMARY KEY, v TEXT)")

def x_admin_ok(pw):
    r = x_q("SELECT v FROM x_cfg WHERE k='adminpw'")
    return _check(r[0]["v"], pw) if r else secrets.compare_digest(pw.encode(), ADMIN_PASS.encode())

X_WEAK_WORDS = set("""password passw0rd pass admin administrator root user guest test demo login welcome qwerty qwertyuiop asdfgh asdfghjkl zxcvbnm abc abcd abcde abcdef
iloveyou letmein monkey dragon master sunshine princess football baseball superman batman shadow michael jordan hello freedom whatever trustno1 secret
buddha dhamma sangha temple wat monk phra thai thailand bangkok somice somsai sangkha 1q2w3e 1qaz2wsx qazwsx zaq12wsx""".split())
X_WEAK_NUMS = set("""123456 1234567 12345678 123456789 1234567890 0123456789 987654321 0987654321 9876543210 111111 000000 123123 654321 112233 121212 696969 123321 666666 888888 999999 555555
11111111 00000000 12341234 11223344 12121212 123456789a a123456789 1q2w3e4r 1q2w3e4r5t 159753 147258369 789456123 987456321 147852369 123654789 1111111111 0000000000 2222222222 1212121212 1122334455""".split())
X_KEYROWS = ["qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "ๅ/-ภถุึคตจขช"]

def x_weak(pw, user=""):
    low = pw.lower(); core = re.sub(r"[^a-z]", "", low)
    if len(pw) < 8: return "สั้นเกินไป (ต้องอย่างน้อย 8 ตัวอักษร)"
    if low in X_WEAK_NUMS or low in X_WEAK_WORDS or (core in X_WEAK_WORDS and len(pw) <= len(core) + 6): return "เป็นรหัสที่คนทั่วไปใช้กัน"
    if len(set(low)) <= 3 or re.fullmatch(r"(.+?)\1+", low): return "ตัวอักษรซ้ำกันเกินไป"
    run = best = 1
    for a, b in zip(pw, pw[1:]):
        d = (ord(b) - ord(a)) if not (a.isdigit() and b.isdigit()) else ((int(b) - int(a) + 5) % 10 - 5)
        run = run + 1 if (d in (1, -1) and (run == 1 or d == last)) else 2 if d in (1, -1) else 1
        last = d if d in (1, -1) else 0; best = max(best, run)
    if best >= 6 or best >= len(pw) * 0.7: return "เรียงลำดับตัวเลข/ตัวอักษรต่อกันเกินไป"
    for row in X_KEYROWS:
        for k in range(len(row) - 4):
            if row[k:k + 5] in low or row[k:k + 5][::-1] in low: return "เรียงตามแป้นพิมพ์"
    if len({c.isdigit() and "d" or c.isalpha() and "a" or "s" for c in pw}) < 2: return "ต้องผสมตัวอักษรกับตัวเลขหรือสัญลักษณ์"
    if len(user) >= 3 and user.lower() in low: return "มีชื่อผู้ใช้อยู่ในรหัส"
    return None

X_PWF = {"password", "new_password", "pw", "new_pw"}
@app.before_request
def x_pwguard():
    if request.method != "POST" or any(w in request.path for w in ("login", "signin", "changepw")): return None
    if request.form.get("do") == "login": return None
    for k in X_PWF:
        v = request.form.get(k)
        if v:
            why = x_weak(v, request.form.get("username", "") or request.form.get("name", ""))
            if why:
                return x_page("รหัสง่ายเกินไป", "<section>🔒 ตั้งรหัสนี้ไม่ได้: {{why}}<br>กรุณาเปลี่ยนเป็นรหัสที่ยากกว่านี้ ยาวอย่างน้อย 8 ตัว ผสมตัวอักษรและตัวเลข ไม่เป็นคำทั่วไปหรือเรียงต่อกัน<br><br><a href='javascript:history.back()'>← กลับไปแก้ไข</a></section>", why=why), 400

X_ACCTS = [("admin", None, None), ("temple_admin", "user_id", "temple_admins"), ("preceptor", "user_id", "preceptors"), ("employee", "user_id", "employees"), ("vinaya", "vinaya_id", "vinaya_officers")]
X_SIDS = [("lottery_staff_id", "lottery_staff", "พนักงานสลาก"), ("store_user_id", "store_users", "ร้านค้า"), ("social_user_id", "social_users", "วิดีโอ")]

def x_ids():
    out, r = [], session.get("role")
    if r == "admin": out.append(("admin", "ผู้ดูแลระบบ"))
    for role, key, tb in X_ACCTS[1:]:
        if r == role and session.get(key): out.append((tb, "บัญชีเจ้าหน้าที่ (" + role + ")", session[key]))
    for key, tb, label in X_SIDS:
        if session.get(key): out.append((tb, label, session[key]))
    if session.get("xm"): out.append(("x_members", "กรรมการมหาเถรสมาคม", session["xm"]))
    if session.get("acct"): out.append(("x_bank", "ธนาคาร", session["acct"]))
    return [(i,) + t for i, t in enumerate(out)]
app.jinja_env.globals["x_ids"] = x_ids

@app.route("/x/changepw", methods=["GET", "POST"])
def x_changepw():
    ids = x_ids()
    if not ids:
        flash("เข้าสู่ระบบก่อนจึงจะเปลี่ยนรหัสได้"); return redirect("/admin/login")
    if request.method == "POST":
        require_csrf(); f = request.form
        pick = next((i for i in ids if str(i[0]) == f.get("who")), ids[0] if len(ids) == 1 else None)
        if not pick: flash("เลือกบัญชีที่จะเปลี่ยนรหัส")
        else:
            tb, who = pick[1], (pick[3] if len(pick) > 3 else "")
            new = f.get("new", "")
            if tb == "admin": ok, user = x_admin_ok(f.get("cur", "")), ADMIN_USER
            else:
                col, key = {"x_members": ("pw", "name"), "x_bank": ("pw", "no")}.get(tb, ("password_hash", "id"))
                row = x_q(f"SELECT * FROM {tb} WHERE {key}=?", (who,))
                ok = bool(row) and _check(row[0][col], f.get("cur", "")); user = (row[0]["username"] if row and "username" in row[0].keys() else row[0]["name"] if row and "name" in row[0].keys() else "") if row else ""
            why = x_weak(new, user) if ok else None
            if not ok: flash("รหัสปัจจุบันไม่ถูกต้อง")
            elif new != f.get("confirm"): flash("รหัสใหม่กับช่องยืนยันไม่ตรงกัน")
            elif why: flash("รหัสง่ายเกินไป: " + why + " กรุณาตั้งรหัสที่ยากกว่านี้")
            else:
                if tb == "admin": x_q("INSERT OR REPLACE INTO x_cfg VALUES('adminpw',?)", (_hash(new),))
                else: x_q(f"UPDATE {tb} SET {col}=? WHERE {key}=?", (_hash(new), who))
                flash("เปลี่ยนรหัสเรียบร้อยแล้ว")
        return redirect(url_for("x_changepw"))
    return x_page("เปลี่ยนรหัสผ่าน", "<section><form method=post>" + H + "{% if ids|length>1 %}<select name=who>{% for i in ids %}<option value={{i[0]}}>{{i[2]}}</option>{% endfor %}</select>{% endif %}<input type=password name=cur placeholder='รหัสปัจจุบัน' autocomplete=current-password required><input type=password name=new placeholder='รหัสใหม่ (8 ตัวขึ้นไป ผสมตัวอักษรและตัวเลข)' autocomplete=new-password required><input type=password name=confirm placeholder='ยืนยันรหัสใหม่' autocomplete=new-password required><button>ตกลง</button></form></section>", ids=ids)

# ===================== เกมนอก + ธีมร่วม + วิดีโอ/ความคิดเห็น =====================
def x_theme_css(kind):
    w = x_q("SELECT theme FROM x_web")[0]; _, bg, paper, ink, ac = X_THEMES[w["theme"]]
    v = f"--a:{ac};--b1:color-mix(in srgb,{ac} 22%,{bg});--b2:{bg}" if kind == "sim" else f"--gold:{ac};--panel:{paper};--emerald:{ac};--gold-soft:{ac}38"
    return f"<style>:root{{{v}}}body{{background:{bg}!important;color:{ink}!important}}</style>"

X_PWBTN = '<a href="/x/changepw" style="position:fixed;bottom:8px;left:8px;z-index:9999;background:#000a;color:#fff;padding:7px 12px;border-radius:99px;text-decoration:none;font-size:13px">🔑 เปลี่ยนรหัส</a>'

def x_embed_hooks(sub, kind):
    @sub.after_request
    def _h(resp):
        if resp.mimetype == "text/html" and request.path == "/" and not resp.direct_passthrough:
            h = resp.get_data(as_text=True)
            if kind == "game": h = re.sub(r"""(['"`])/api/""", r"\1/game/api/", h)
            resp.set_data(h.replace("</body>", x_theme_css(kind) + X_PWBTN + "</body>"))
        return resp
x_embed_hooks(wat_sim.app, "sim"); x_embed_hooks(x_game.app, "game")

# ----- วิดีโอ: ลงคลิปจากคลังวิดีโอ ไม่จำกัดความยาว -----
X_VEXT = ("mp4", "webm", "mov", "m4v", "3gp", "mkv")
for _s in ("CREATE TABLE IF NOT EXISTS x_sban(user_id INTEGER PRIMARY KEY, at TEXT)",
           "CREATE TABLE IF NOT EXISTS x_cmedia(comment_id INTEGER PRIMARY KEY, file TEXT)"): x_q(_s)

@app.before_request
def x_social_guard():
    if request.path.startswith("/social") and request.method == "POST" and x_q("SELECT 1 FROM x_sban WHERE user_id=?", (session.get("social_user_id", 0),)):
        return x_page("ช่องถูกระงับ", "<section>ช่องของคุณถูกระงับโดยผู้ดูแล</section>"), 403

def x_save_video(up):
    ext = (up.filename.rsplit(".", 1)[-1] if "." in up.filename else "").lower()
    if ext not in X_VEXT: return None
    fn = "socialvid_" + secrets.token_hex(10) + "." + ext; up.save(os.path.join(str(UPLOAD_DIR), fn)); return fn

@app.post("/x/api/postvideo")
def x_postvideo():
    uid = session.get("social_user_id")
    if not uid: abort(401)
    require_csrf(); up = request.files.get("video"); fn = x_save_video(up) if up and up.filename else None
    if not fn: return jsonify(ok=False, msg="ไฟล์วิดีโอไม่รองรับ (mp4, webm, mov, m4v, 3gp, mkv)"), 400
    c = db()
    try:
        c.execute("INSERT INTO social_posts(user_id,caption,video_file,created_at) VALUES(?,?,?,?)", (uid, request.form.get("caption", "").strip()[:1000], fn, now())); c.commit()
    finally: c.close()
    return jsonify(ok=True)

@app.route("/x/api/comments/<int:pid>", methods=["GET", "POST"])
def x_comments(pid):
    uid = session.get("social_user_id")
    if not uid: abort(401)
    if request.method == "POST":
        require_csrf()
        if x_q("SELECT 1 FROM x_sban WHERE user_id=?", (uid,)): abort(403)
        t, up, fn = request.form.get("text", "").strip()[:1000], request.files.get("file"), ""
        if up and up.filename:
            ext = up.filename.rsplit(".", 1)[-1].lower()
            if ext in X_VEXT: fn = x_save_video(up)
            elif ext in ("png", "jpg", "jpeg", "gif", "webp"): fn = "cm_" + secrets.token_hex(8) + "." + ext; up.save(os.path.join(X_DIR, fn))
            else: abort(400)
        if t or fn:
            c = db()
            try:
                cur = c.execute("INSERT INTO social_comments(post_id,user_id,text,created_at) VALUES(?,?,?,?)", (pid, uid, t, now()))
                if fn: c.execute("INSERT INTO x_cmedia VALUES(?,?)", (cur.lastrowid, fn))
                c.commit()
            finally: c.close()
        return jsonify(ok=True)
    rows = x_q("SELECT c.id,c.text,c.created_at at,u.display_name dn,u.username un,u.id uid,m.file FROM social_comments c JOIN social_users u ON u.id=c.user_id LEFT JOIN x_cmedia m ON m.comment_id=c.id WHERE c.post_id=? ORDER BY c.id", (pid,))
    return jsonify([dict(id=r["id"], text=r["text"], at=r["at"][11:16], name=r["dn"] or r["un"], mine=r["uid"] == uid, file=r["file"] or "",
                         kind=("video" if (r["file"] or "").rsplit(".", 1)[-1] in X_VEXT else "img" if r["file"] else ""),
                         url=("/uploads/" + r["file"] if (r["file"] or "").startswith("socialvid_") else "/x/media/" + r["file"]) if r["file"] else "") for r in rows])

@app.get("/x/media/<name>")
def x_media(name):
    return send_from_directory(X_DIR, name)

X_SOCIAL_JS = """<style>#cmx{position:fixed;inset:0;background:#000d;z-index:10000;display:none;flex-direction:column;color:#fff}#cmx.on{display:flex}#cml{flex:1;overflow-y:auto;padding:14px}#cml p{background:#fff2;border-radius:14px;padding:8px 12px;width:fit-content;max-width:85%;margin:8px 0}#cml p.me{margin-left:auto;background:#7a4b24}#cml small{display:block;opacity:.7}#cmb{display:flex;gap:6px;padding:10px;background:#111}#cmb input[type=text]{flex:1;padding:10px;border-radius:99px;border:0}#cmb button,#cmb label{background:#7a4b24;color:#fff;border:0;border-radius:99px;padding:10px 14px}#cml img,#cml video{max-width:100%;border-radius:10px}</style>
<div id=cmx><div style="padding:12px;display:flex;justify-content:space-between"><b>💬 ความคิดเห็น</b><button onclick="cmClose()" style="background:none;color:#fff;border:0;font-size:22px">✕</button></div><div id=cml></div>
<div id=cmb><label>📎<input type=file id=cmf accept="image/*,video/*" hidden></label><input type=text id=cmt placeholder="พิมพ์ความคิดเห็น..."><button onclick="cmSend()">ส่ง</button></div></div>
<script>let cmP=0,cmTimer=0,cmN=-1;
window.commentPost=function(id){cmP=id;cmN=-1;document.getElementById('cmx').classList.add('on');cmLoad();cmTimer=setInterval(cmLoad,1500)};
function cmClose(){document.getElementById('cmx').classList.remove('on');clearInterval(cmTimer)}
async function cmLoad(){const r=await fetch('/x/api/comments/'+cmP);if(!r.ok)return;const d=await r.json();if(d.length==cmN)return;cmN=d.length;const L=document.getElementById('cml');L.innerHTML='';d.forEach(m=>{const p=document.createElement('p'),h=document.createElement('small');if(m.mine)p.className='me';h.textContent=m.name+' · '+m.at;p.append(h,m.text);if(m.file){const e=document.createElement(m.kind=='video'?'video':'img');e.src=m.url;if(m.kind=='video')e.controls=true;p.append(document.createElement('br'),e)}L.append(p)});if(!d.length)L.textContent='ยังไม่มีความคิดเห็น';L.scrollTop=1e9}
async function cmSend(){const fd=new FormData();fd.set('_csrf',csrf);fd.set('text',document.getElementById('cmt').value);const f=document.getElementById('cmf').files[0];if(f)fd.set('file',f);const r=await fetch('/x/api/comments/'+cmP,{method:'POST',body:fd});if(r.ok){document.getElementById('cmt').value='';document.getElementById('cmf').value='';cmN=-1;cmLoad()}else alert('ส่งไม่ได้')}
</script>"""
X_VIDEO_JS = """<script>(()=>{const f=document.getElementById('postForm');if(!f)return;const box=document.createElement('div');box.innerHTML='<label>🎬 วิดีโอจากคลังวิดีโอ (ยาวกี่นาทีก็ได้)</label><input type=file id=xv accept="video/*"><progress id=xp value=0 max=1 hidden style="width:100%"></progress>';f.insertBefore(box,f.querySelector('button[type=submit],button:not([type])')||null);
f.addEventListener('submit',e=>{const v=document.getElementById('xv').files[0];if(!v)return;e.preventDefault();e.stopImmediatePropagation();const fd=new FormData();fd.set('_csrf',f.querySelector('[name=_csrf]').value);fd.set('caption',f.querySelector('[name=caption]').value);fd.set('video',v);const x=new XMLHttpRequest(),pg=document.getElementById('xp');pg.hidden=false;x.upload.onprogress=ev=>{pg.value=ev.loaded/ev.total};x.onload=()=>{if(x.status==200)location='/social';else alert((JSON.parse(x.responseText||'{}').msg)||'อัปโหลดไม่สำเร็จ')};x.open('POST','/x/api/postvideo');x.send(fd)},true)})()</script>"""

@app.route("/x/socialadmin", methods=["GET", "POST"])
@admin_required
def x_socialadmin():
    if request.method == "POST":
        require_csrf(); f = request.form; do = f.get("do"); i = f.get("id", type=int)
        c = db()
        try:
            if do == "ban": c.execute("INSERT OR IGNORE INTO x_sban VALUES(?,?)", (i, now()))
            elif do == "unban": c.execute("DELETE FROM x_sban WHERE user_id=?", (i,))
            elif do == "delpost": c.execute("DELETE FROM social_posts WHERE id=?", (i,))
            elif do == "deluser": c.execute("DELETE FROM social_posts WHERE user_id=?", (i,)); c.execute("DELETE FROM social_users WHERE id=?", (i,)); c.execute("DELETE FROM x_sban WHERE user_id=?", (i,))
            c.commit()
        finally: c.close()
        return redirect(url_for("x_socialadmin"))
    return x_page("จัดการวิดีโอและช่อง", "{% for u in users %}<section><b>{{u.display_name or u.username}}</b> (@{{u.username}}) · {{u.n}} คลิป{% if u.banned %} · 🚫 ถูกแบน{% endif %}<form method=post onsubmit=\"return confirm('ยืนยัน?')\">" + H + "<input type=hidden name=id value={{u.id}}><button name=do value={{'unban' if u.banned else 'ban'}}>{{'ปลดแบนช่อง' if u.banned else 'แบนช่อง'}}</button><button name=do value=deluser style='background:#9a3c32'>ลบช่อง/บัญชี</button></form></section>{% endfor %}<h2>คลิปทั้งหมด</h2>{% for p in posts %}<section>{{p.name}}: {{p.caption}}{% if p.video_file %}<video src='/uploads/{{p.video_file}}' controls preload=none></video>{% endif %}<form method=post onsubmit=\"return confirm('ลบคลิปนี้?')\">" + H + "<input type=hidden name=id value={{p.id}}><button name=do value=delpost style='background:#9a3c32'>ลบคลิป</button></form></section>{% endfor %}",
        users=x_q("SELECT u.*, (SELECT COUNT(*) FROM social_posts WHERE user_id=u.id) n, (SELECT 1 FROM x_sban WHERE user_id=u.id) banned FROM social_users u ORDER BY u.id DESC"),
        posts=x_q("SELECT p.id,p.caption,p.video_file,COALESCE(NULLIF(u.display_name,''),u.username) name FROM social_posts p JOIN social_users u ON u.id=p.user_id ORDER BY p.id DESC LIMIT 100"))

# ===================== ธนาคารกลาง: ทุกระบบใช้เงินชุดเดียวกัน =====================
# ระบบใหม่ในอนาคตให้เรียก x_bank_credit / x_bank_debit / x_bank_balance เท่านั้น (ห้ามสร้างยอดเงินแยก)
import threading
from types import SimpleNamespace

def _x_acct(c, who):
    return c.execute("SELECT * FROM x_bank WHERE no=? OR lower(name)=lower(?)", (str(who), str(who))).fetchone()

def x_bank_balance(who):
    r = x_q("SELECT bal FROM x_bank WHERE no=? OR lower(name)=lower(?)", (str(who), str(who)))
    return float(r[0]["bal"]) if r else None

def x_bank_credit(who, amt, src="ระบบ"):
    c = db()
    try:
        c.execute("BEGIN IMMEDIATE"); a = _x_acct(c, who)
        if not a or amt <= 0: c.rollback(); return False
        c.execute("UPDATE x_bank SET bal=bal+? WHERE no=?", (amt, a["no"])); c.execute("INSERT INTO x_tx(src,dst,amt,at) VALUES(?,?,?,?)", (src, a["no"], amt, now())); c.commit(); return True
    finally: c.close()

def x_bank_debit(who, amt, dst="ระบบ"):
    c = db()
    try:
        c.execute("BEGIN IMMEDIATE"); a = _x_acct(c, who)
        if not a or amt <= 0 or c.execute("UPDATE x_bank SET bal=bal-? WHERE no=? AND bal>=?", (amt, a["no"], amt)).rowcount != 1: c.rollback(); return False
        c.execute("INSERT INTO x_tx(src,dst,amt,at) VALUES(?,?,?,?)", (a["no"], dst, amt, now())); c.commit(); return True
    finally: c.close()

BANK = SimpleNamespace(balance=x_bank_balance, credit=x_bank_credit, debit=x_bank_debit)
wat_sim.BANK = BANK; x_game.BANK = BANK

def x_game_auth(username, pw):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{3,20}", username): return False
    r = x_q("SELECT * FROM x_bank WHERE lower(name)=?", (username,))
    if not r or not _check(r[0]["pw"], pw): return False
    salt = secrets.token_hex(8); ph = x_game._hash_password(pw, salt)
    with x_game.DB_LOCK:
        c = sqlite3.connect(x_game.DB_PATH)
        try:
            if c.execute("SELECT 1 FROM users WHERE username=?", (username,)).fetchone(): c.execute("UPDATE users SET salt=?,password_hash=? WHERE username=?", (salt, ph, username))
            else: c.execute("INSERT INTO users(username,display_name,salt,password_hash,balance,created_at) VALUES(?,?,?,?,?,?)", (username, r[0]["name"], salt, ph, float(r[0]["bal"]), time.time()))
            c.commit()
        finally: c.close()
    return True

X_GLOCK = threading.RLock(); X_GSKIP = ("/api/sync", "/api/chat_send", "/api/gold/market", "/api/logout")

@x_game.app.before_request
def x_gsync_in():
    if not request.path.startswith("/api/") or request.path in X_GSKIP: return None
    X_GLOCK.acquire(); g.xlock = True; snap = {}
    rows = x_q("SELECT lower(name) n, bal FROM x_bank")
    with x_game.DB_LOCK:
        c = sqlite3.connect(x_game.DB_PATH)
        try:
            for r in rows:
                if c.execute("UPDATE users SET balance=? WHERE username=?", (float(r["bal"]), r["n"])).rowcount: snap[r["n"]] = float(r["bal"])
            c.commit()
        finally: c.close()
    g.xsnap = snap

@x_game.app.teardown_request
def x_gsync_out(exc):
    if not getattr(g, "xlock", False): return
    try:
        with x_game.DB_LOCK:
            c = sqlite3.connect(x_game.DB_PATH)
            try: now_bal = {n: c.execute("SELECT balance FROM users WHERE username=?", (n,)).fetchone() for n in g.xsnap}
            finally: c.close()
        for n, row in now_bal.items():
            d = (float(row[0]) - g.xsnap[n]) if row else 0
            if abs(d) < 1e-9: continue
            no = x_q("SELECT no FROM x_bank WHERE lower(name)=?", (n,))[0]["no"]
            x_q("UPDATE x_bank SET bal=MAX(0,bal+?) WHERE no=?", (d, no))
            x_q("INSERT INTO x_tx(src,dst,amt,at) VALUES(?,?,?,?)", ("เกมนอก", no, d, now()) if d > 0 else (no, "เกมนอก", -d, now()))
    finally:
        g.xlock = False; X_GLOCK.release()

# ===================== ระบบตั้งฉายา (พระอุปัชฌาย์) =====================
import random as _rnd
X_PRE = "ธมฺม ปญฺญา สีล สุ ธีร วิมล อรุณ จนฺท สุริย ปภสฺสร อภิ วิชฺชา กิตฺติ ขนฺติ เมตฺตา กรุณา มุทิตา อุเปกฺขา สติ สมาธิ วีริย ปีติ ปสาท สทฺธา หิริ วิสุทฺธิ ชุติ ญาณ ปทีป อาโลก มงฺคล สนฺติ สุขุม สุจิ สุภ สุนฺทร อุตฺตม ปุญฺญ กุสล ชิน พุทฺธ สงฺฆ สมฺมา โพธิ ปรมตฺถ อนุตฺตร วิเวก สิริ เตช อมร นิพฺพาน ปวร วชิร รตน ปทุม ภทฺท".split()
X_SUF = "วโร ธโร ปาโล นนฺโท ญาโณ สโร คุตฺโต รกฺขิโต ธมฺโม จาโร มิตฺโต สกฺโก เสฏฺโฐ วฑฺฒโน พโล ธโช กโร ทีโป สาโร เตโช ชโย ภทฺโท โสภโณ สุโภ วิสุทฺโธ สนฺโต ทนฺโต ทตฺโต เทโว โชติโก ปภาโส อุตฺตโม นาโค สีโห ปโยโค วีโร ปิโย ธีโร สุโข จิตฺโต คมฺภีโร อาภโร".split()
_all = list(dict.fromkeys(a + b for a in X_PRE for b in X_SUF)); _rnd.Random(2569).shuffle(_all)
X_ALIAS = {"มหานิกาย": _all[0::2], "ธรรมยุต": _all[1::2]}   # สองนิกายไม่มีชื่อซ้ำกันเลย
assert all(len(v) >= 1000 for v in X_ALIAS.values())
x_q("CREATE TABLE IF NOT EXISTS x_alias(name TEXT PRIMARY KEY, at TEXT)")

def x_alias_used():
    u = {r["monastic_name"].strip() for r in x_q("SELECT monastic_name FROM ordination_requests WHERE monastic_name<>''")}
    return u | {r["name"] for r in x_q("SELECT name FROM x_alias")}

@app.get("/x/api/alias")
def x_alias_api():
    if session.get("role") not in ("preceptor", "admin"): abort(403)
    nk = request.args.get("nikaya", "มหานิกาย"); pool = X_ALIAS.get(nk)
    if not pool: abort(400)
    used = x_alias_used(); free = [n for n in pool if n not in used]
    return jsonify(name=_rnd.choice(free) if free else "", remaining=len(free), total=len(pool))

@app.before_request
def x_alias_guard():
    if request.method != "POST" or request.path != "/preceptor" or request.form.get("action") != "complete": return None
    name = request.form.get("monastic_name", "").strip(); oid = request.form.get("id", type=int)
    if not name: return None
    if name in {r["monastic_name"].strip() for r in x_q("SELECT monastic_name FROM ordination_requests WHERE monastic_name<>'' AND id<>?", (oid or 0,))} | {r["name"] for r in x_q("SELECT name FROM x_alias")}:
        return x_page("ฉายาซ้ำ", "<section>⚠️ ฉายา “{{n}}” มีผู้ใช้แล้ว ไม่สามารถตั้งซ้ำได้ กรุณากด “ตั้งฉายา” เพื่อสุ่มชื่อใหม่ หรือพิมพ์ชื่ออื่น<br><br><a href='javascript:history.back()'>← กลับ</a></section>", n=name), 400
    x_q("INSERT OR IGNORE INTO x_alias VALUES(?,?)", (name, now()))

X_ALIAS_JS = """<script>document.querySelectorAll('input[name=monastic_name]').forEach(i=>{const d=document.createElement('div');d.style.cssText='display:flex;gap:6px;margin:6px 0;flex-wrap:wrap';d.innerHTML='<select style="flex:1"><option>มหานิกาย</option><option>ธรรมยุต</option></select><button type=button style="flex:2">🪷 ตั้งฉายา (สุ่มไม่ซ้ำ)</button><small style="width:100%"></small>';i.after(d);const [sel,btn,info]=d.children;btn.onclick=async()=>{const r=await fetch('/x/api/alias?nikaya='+encodeURIComponent(sel.value));if(!r.ok)return alert('ตั้งฉายาไม่ได้');const j=await r.json();if(!j.name)return alert('ฉายาของนิกายนี้ถูกใช้ครบแล้ว');i.value=j.name;info.textContent='ฉายาที่เหลือในนิกายนี้ '+j.remaining+' จาก '+j.total+' (กดซ้ำเพื่อสุ่มใหม่ แก้เองได้)'}})</script>"""

if __name__ == "__main__":
    host=os.environ.get("HOST","0.0.0.0")
    port=int(os.environ.get("PORT","5000"))
    app.run(host=host,port=port,debug=False)
