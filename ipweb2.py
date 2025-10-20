# app.py
from flask import Flask, render_template_string, request, redirect, url_for, flash, session, Response
import sqlite3, os, threading, ipaddress, datetime, csv, io, re
from werkzeug.security import generate_password_hash, check_password_hash
from lounge import lounge_bp 
app = Flask(__name__)
app.secret_key = os.environ.get("APP_SECRET", "change-this-in-prod")  # 실제 운용시 강한 값으로 설정
from flask import Flask
from lounge import lounge_bp  # ✅ 새 파일 import

app = Flask(__name__)
app.secret_key = "supersecret"

# Blueprint 등록
app.register_blueprint(lounge_bp)

@app.route("/")
@app.route("/")
def home():
    return """
    <h1>사내 웹 시스템</h1>
    <p>환영합니다 👋</p>
    <ul>
      <li><a href='/lounge'>💬 잡담방</a></li>
      <li><a href='/admin/login'>🔐 관리자 로그인</a></li>
      <li><a href='/request'>📦 IP 신청 페이지</a></li>
    </ul>
    """

# ===== 설정 =====
NETWORK_CIDR   = os.environ.get("NETWORK_CIDR", "10.20.0.0/24")
POOL_START_IP  = os.environ.get("POOL_START_IP", "10.20.0.100")
POOL_END_IP    = os.environ.get("POOL_END_IP",   "10.20.0.200")
DB_PATH        = os.environ.get("DB_PATH", "ipalloc.db")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin1234")  # 관리자 로그인 비밀번호 (환경변수로 설정 권장)
# ================

lock = threading.Lock()

# ----------------- 템플릿(생략된 부분은 이전과 동일) -----------------
# (간결화를 위해 템플릿은 이전 버전 구조와 동일하게 유지. 필요하면 UI 수정 포함해 확장 가능)
USER_PAGE = """
<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <title>사내 IP 신청 시스템</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    body {font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 24px; max-width: 760px;}
    .card {border: 1px solid #ddd; border-radius: 12px; padding: 20px; margin-bottom: 18px;}
    label {display:block; margin: 8px 0 4px;}
    input {width:100%; padding:10px; border:1px solid #ccc; border-radius:8px;}
    button {padding:10px 14px; border:0; border-radius:10px; background:#0a7cff; color:#fff; cursor:pointer; margin-top:12px;}
    table {width:100%; border-collapse: collapse; margin-top: 6px;}
    th, td {padding:10px; border-bottom:1px solid #eee; text-align:left; font-size:14px;}
    .muted {color:#666; font-size:13px;}
    .flash {background:#fff8d1; border:1px solid #f0e1a1; padding:10px 12px; border-radius:8px; margin-bottom:12px;}
  </style>
</head>
<body>
  <h1>사내 IP 신청 시스템</h1>
  <p class="muted">대역: {{net}} / 풀: {{start_ip}} – {{end_ip}}</p>

  {% with messages = get_flashed_messages() %}
    {% if messages %}
      {% for m in messages %}
        <div class="flash">{{ m }}</div>
      {% endfor %}
    {% endif %}
  {% endwith %}

  <div class="card">
    <h3>새 IP 신청</h3>
    <form method="post" action="{{ url_for('request_ip') }}">
      <label>고유번호</label>
      <input name="unique_id" required>
      <label>이름</label>
      <input name="name" required>
      <label>부서</label>
      <input name="department" required>
      <label>패스워드</label>
      <input type="password" name="password" required>
      <button type="submit">신청하기</button>
    </form>
    <p class="muted">※ 관리자가 승인 후 IP가 할당됩니다.</p>
  </div>

  <div class="card">
    <h3>신청 조회</h3>
    <form method="get" action="{{ url_for('lookup') }}">
      <label>고유번호</label>
      <input name="unique_id" required>
      <label>패스워드</label>
      <input type="password" name="password" required>
      <button type="submit">조회</button>
    </form>
  </div>

  {% if records %}
  <div class="card">
    <h3>신청 정보</h3>
    <table>
      <thead><tr><th>고유번호</th><th>이름</th><th>부서</th><th>IP</th><th>상태</th><th>시간</th></tr></thead>
      <tbody>
      {% for r in records %}
        <tr>
          <td>{{ r['unique_id'] }}</td>
          <td>{{ r['name'] }}</td>
          <td>{{ r['department'] }}</td>
          <td>{{ r['ip'] or '-' }}</td>
          <td>{{ r['status'] }}</td>
          <td>{{ r['requested_at'] }}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
  {% endif %}

  <p class="muted">© {{year}} Internal IP Allocator</p>
</body>
</html>
"""
ADMIN_PAGE = """
<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <title>IP 관리자 대시보드</title>
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <style>
    body {font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 24px;}
    table {width:100%; border-collapse: collapse;}
    th, td {padding:10px; border-bottom:1px solid #eee; text-align:left;}
    th {background:#f8f8f8;}
    .approved {color:green; font-weight:600;}
    .pending {color:#c00; font-weight:600;}
    form {display:inline;}
    button {padding:5px 10px; border:0; border-radius:6px; cursor:pointer;}
    .approve {background:#0a7cff; color:white;}
    .delete {background:#ff5252; color:white;}
    .flash {background:#fff8d1; border:1px solid #f0e1a1; padding:10px; border-radius:8px; margin-bottom:12px;}
  </style>
</head>
<body>
  <h1>🛠 관리자 대시보드</h1>
  <p><a href="{{ url_for('index') }}">← 사용자 페이지로 돌아가기</a></p>

  <form method="get" action="{{ url_for('export_csv') }}">
    <input type="hidden" name="key" value="{{ key }}">
    <button type="submit">📄 CSV 내보내기</button>
  </form>

  {% with messages = get_flashed_messages() %}
    {% if messages %}
      {% for m in messages %}
        <div class="flash">{{ m }}</div>
      {% endfor %}
    {% endif %}
  {% endwith %}

  <table>
    <thead>
      <tr>
        <th>고유번호</th><th>이름</th><th>부서</th><th>상태</th><th>IP</th><th>신청일</th><th>승인일</th><th>조치</th>
      </tr>
    </thead>
    <tbody>
      {% for r in records %}
      <tr>
        <td>{{ r['unique_id'] }}</td>
        <td>{{ r['name'] }}</td>
        <td>{{ r['department'] }}</td>
        <td class="{{ 'approved' if r['status']=='승인됨' else 'pending' }}">{{ r['status'] }}</td>
        <td>{{ r['ip'] or '-' }}</td>
        <td>{{ r['requested_at'] }}</td>
        <td>{{ r['approved_at'] or '-' }}</td>
        <td>
          {% if r['status'] == '대기중' %}
          <form method="post" action="{{ url_for('approve_action', unique_id=r['unique_id']) }}">
            <input type="hidden" name="key" value="{{ key }}">
            <button class="approve" type="submit">승인</button>
          </form>
          {% endif %}
          <form method="post" action="{{ url_for('delete_action', unique_id=r['unique_id']) }}">
            <input type="hidden" name="key" value="{{ key }}">
            <button class="delete" type="submit">삭제</button>
          </form>
        </td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
</body>
</html>
"""
LOGIN_PAGE = """
<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>관리자 로그인</title></head><body>
  <h3>관리자 로그인</h3>
  {% with messages = get_flashed_messages() %}
    {% if messages %}{% for m in messages %}<div style="background:#fff8d1;padding:8px;margin-bottom:8px;">{{m}}</div>{% endfor %}{% endif %}
  {% endwith %}
  <form method="post">
    <label>비밀번호</label>
    <input type="password" name="password" required>
    <button type="submit">로그인</button>
  </form>
</body></html>
"""
# --------------------------------------------------------------------

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def column_exists(cur, table, column):
    cur.execute(f"PRAGMA table_info({table})")
    cols = [r["name"] for r in cur.fetchall()]
    return column in cols

def init_db():
    con = db()
    cur = con.cursor()
    # 테이블이 없으면 생성 (password 컬럼은 NULL 허용해서 마이그레이션 유연)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS ip_requests (
            unique_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            department TEXT NOT NULL,
            password TEXT,
            ip TEXT,
            status TEXT NOT NULL,
            requested_at TEXT NOT NULL,
            approved_at TEXT
        )
    """)
    # 만약 password 컬럼이 없으면 추가 (안전하게 처리)
    # (PRAGMA로 존재 여부 확인)
    if not column_exists(cur, "ip_requests", "password"):
        try:
            cur.execute("ALTER TABLE ip_requests ADD COLUMN password TEXT;")
        except Exception:
            pass
    con.commit()
    con.close()

def list_used_ips():
    con = db()
    cur = con.cursor()
    cur.execute("SELECT ip FROM ip_requests WHERE ip IS NOT NULL")
    rows = [r["ip"] for r in cur.fetchall()]
    con.close()
    return set(rows)

def get_next_free_ip():
    used = list_used_ips()
    start = int(ipaddress.ip_address(POOL_START_IP))
    end   = int(ipaddress.ip_address(POOL_END_IP))
    for i in range(start, end + 1):
        candidate = str(ipaddress.ip_address(i))
        if candidate not in used:
            return candidate
    return None

# ----- 비밀번호 규칙 검사 함수 -----
# 기본 규칙: 최소 8자, 대문자1개, 소문자1개, 숫자1개, 특수문자1개
PWD_RULES_REGEX = re.compile(r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^\w\s]).{8,}$')
def valid_password_rule(pw: str) -> bool:
    return bool(PWD_RULES_REGEX.match(pw))

# ----------------- 라우트 -----------------
@app.route("/")
def index():
    # 사용자 페이지 (템플릿 간단화: 실제로는 이전 USER_PAGE 전체 문자열 사용)
    return render_template_string(USER_PAGE, records=None, net=NETWORK_CIDR,
                                  start_ip=POOL_START_IP, end_ip=POOL_END_IP,
                                  year=datetime.datetime.now().year)

@app.route("/request", methods=["POST"])
def request_ip():
    unique_id = request.form.get("unique_id", "").strip()
    name      = request.form.get("name", "").strip()
    dept      = request.form.get("department", "").strip()
    password  = request.form.get("password", "").strip()

    if not all([unique_id, name, dept, password]):
        flash("모든 항목을 입력해 주세요.")
        return redirect(url_for("index"))

    if not valid_password_rule(password):
        flash("비밀번호는 최소 8자, 대문자 1개, 소문자 1개, 숫자 1개, 특수문자 1개를 포함해야 합니다.")
        return redirect(url_for("index"))

    # 비밀번호 해싱 (PBKDF2)
    pw_hash = generate_password_hash(password)

    with lock:
        con = db()
        cur = con.cursor()
        cur.execute("SELECT * FROM ip_requests WHERE unique_id = ?", (unique_id,))
        if cur.fetchone():
            flash("이미 신청된 고유번호입니다.")
            con.close()
            return redirect(url_for("index"))

        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("""
            INSERT INTO ip_requests (unique_id, name, department, password, status, requested_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (unique_id, name, dept, pw_hash, "대기중", now))
        con.commit()
        con.close()
        flash("신청이 완료되었습니다. 관리자가 승인 후 IP가 할당됩니다.")
    return redirect(url_for("index"))

@app.route("/lookup")
def lookup():
    unique_id = request.args.get("unique_id", "").strip()
    password  = request.args.get("password", "").strip()
    if not all([unique_id, password]):
        flash("고유번호와 패스워드를 모두 입력하세요.")
        return redirect(url_for("index"))

    con = db()
    cur = con.cursor()
    cur.execute("SELECT * FROM ip_requests WHERE unique_id = ?", (unique_id,))
    row = cur.fetchone()
    con.close()

    if not row or not row["password"]:
        flash("해당 정보가 존재하지 않거나 비밀번호가 올바르지 않습니다.")
        return redirect(url_for("index"))

    # 해시 비교
    if not check_password_hash(row["password"], password):
        flash("비밀번호가 올바르지 않습니다.")
        return redirect(url_for("index"))

    # 성공 시 정보 노출 (비밀번호는 절대 노출하지 않음)
    flash(f"{row['name']}({row['department']}) - 상태: {row['status']}"
          + (f" / IP: {row['ip']}" if row['ip'] else "")
          + f" / 신청일: {row['requested_at']}")
    return render_template_string(USER_PAGE, records=[row], net=NETWORK_CIDR,
                                  start_ip=POOL_START_IP, end_ip=POOL_END_IP,
                                  year=datetime.datetime.now().year)

# ---------------- 관리자 로그인 (세션 기반) ----------------
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        pw = request.form.get("password", "")
        if pw == ADMIN_PASSWORD:
            session["is_admin"] = True
            return redirect(url_for("admin"))
        else:
            flash("잘못된 관리자 비밀번호입니다.")
            return redirect(url_for("admin_login"))
    return render_template_string(LOGIN_PAGE)

def admin_required(fn):
    from functools import wraps
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return fn(*args, **kwargs)
    return wrapper

@app.route("/admin")
@admin_required
def admin():
    con = db()
    cur = con.cursor()
    cur.execute("SELECT unique_id, name, department, status, ip, requested_at, approved_at FROM ip_requests ORDER BY requested_at DESC")
    rows = cur.fetchall()
    con.close()
    return render_template_string(ADMIN_PAGE, records=rows, key="(session)")

@app.route("/admin/logout")
@admin_required
def admin_logout():
    session.pop("is_admin", None)
    flash("관리자 로그아웃 되었습니다.")
    return redirect(url_for("index"))

@app.route("/approve/<unique_id>", methods=["POST"])
@admin_required
def approve_action(unique_id):
    with lock:
        con = db()
        cur = con.cursor()
        cur.execute("SELECT * FROM ip_requests WHERE unique_id = ?", (unique_id,))
        row = cur.fetchone()
        if not row:
            flash("해당 신청을 찾을 수 없습니다.")
            con.close()
            return redirect(url_for("admin"))
        if row["status"] == "승인됨":
            flash("이미 승인된 신청입니다.")
            con.close()
            return redirect(url_for("admin"))

        ip = get_next_free_ip()
        if not ip:
            flash("가용 IP가 없습니다.")
            con.close()
            return redirect(url_for("admin"))

        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("UPDATE ip_requests SET ip=?, status='승인됨', approved_at=? WHERE unique_id=?",
                    (ip, now, unique_id))
        con.commit()
        con.close()
        flash(f"{unique_id} 승인 완료 → {ip}")
    return redirect(url_for("admin"))

@app.route("/delete/<unique_id>", methods=["POST"])
@admin_required
def delete_action(unique_id):
    con = db()
    cur = con.cursor()
    cur.execute("DELETE FROM ip_requests WHERE unique_id=?", (unique_id,))
    con.commit()
    con.close()
    flash(f"{unique_id} 신청이 삭제되었습니다.")
    return redirect(url_for("admin"))

@app.route("/export_csv")
@admin_required
def export_csv():
    con = db()
    cur = con.cursor()
    # 비밀번호(해시)는 CSV에 포함하지 않음
    cur.execute("SELECT unique_id, name, department, ip, status, requested_at, approved_at FROM ip_requests")
    rows = cur.fetchall()
    con.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["고유번호", "이름", "부서", "IP", "상태", "신청일", "승인일"])
    for r in rows:
        writer.writerow([r["unique_id"], r["name"], r["department"], r["ip"], r["status"], r["requested_at"], r["approved_at"] or ""])

    csv_data = output.getvalue()
    output.close()
    return Response(csv_data, mimetype="text/csv", headers={"Content-Disposition": "attachment;filename=ip_allocations.csv"})

# --------------------------------------------------------

if __name__ == "__main__":
    init_db()
    # 개발용: debug True -> 실제 운영시에는 False
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8080")), debug=True)
