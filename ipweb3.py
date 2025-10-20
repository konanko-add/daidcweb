from flask import Flask, render_template_string, request, redirect, url_for, flash, session, Response
import sqlite3, os, threading, ipaddress, datetime, csv, io, re
from werkzeug.security import generate_password_hash, check_password_hash
from lounge import lounge_bp 
app = Flask(__name__)
app.secret_key = os.environ.get("APP_SECRET", "change-this-in-prod")
app.register_blueprint(lounge_bp)

# ===== 설정 =====
NETWORK_CIDR   = "10.20.0.0/24"
POOL_START_IP  = "10.20.0.100"
POOL_END_IP    = "10.20.0.200"
DB_PATH        = "ipalloc.db"
ADMIN_PASSWORD = "admin1234"
lock = threading.Lock()

# ========================== 템플릿 ==========================
USER_PAGE = """<!doctype html><html lang="ko"><head>
<meta charset="utf-8"><title>사내 IP 신청 시스템</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:24px;max-width:760px;}
.card{border:1px solid #ddd;border-radius:12px;padding:20px;margin-bottom:18px;}
label{display:block;margin:8px 0 4px;}
input{width:100%;padding:10px;border:1px solid #ccc;border-radius:8px;}
button{padding:10px 14px;border:0;border-radius:10px;background:#0a7cff;color:#fff;cursor:pointer;margin-top:12px;}
table{width:100%;border-collapse:collapse;margin-top:6px;}
th,td{padding:10px;border-bottom:1px solid #eee;text-align:left;font-size:14px;}
.muted{color:#666;font-size:13px;}
.flash{background:#fff8d1;border:1px solid #f0e1a1;padding:10px 12px;border-radius:8px;margin-bottom:12px;}
</style></head><body>
<h1 style="display:flex; justify-content:space-between; align-items:center;">
  사내 IP 신청 시스템
  <a href="/lounge" style="font-size:14px; background:#f0f0f0; padding:6px 10px; border-radius:8px; text-decoration:none;">💬 잡담방</a>
</h1>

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
  <label>고유번호</label><input name="unique_id" required>
  <label>이름</label><input name="name" required>
  <label>부서</label><input name="department" required>
  <label>패스워드</label><input type="password" name="password" required>
  <button type="submit">신청하기</button>
</form>
<p class="muted">※ 관리자가 승인 후 IP가 할당됩니다.</p>
</div>

<div class="card">
<h3>신청 조회</h3>
<form method="get" action="{{ url_for('lookup') }}">
  <label>고유번호</label><input name="unique_id" required>
  <label>패스워드</label><input type="password" name="password" required>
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
<td>{{ r['unique_id'] }}</td><td>{{ r['name'] }}</td><td>{{ r['department'] }}</td>
<td>{{ r['ip'] or '-' }}</td><td>{{ r['status'] }}</td><td>{{ r['requested_at'] }}</td>
</tr>
{% endfor %}
</tbody></table>
</div>
{% endif %}
<p class="muted">© {문의사항은 메일로만 주세요</p></body></html>"""

ADMIN_PAGE = """<!doctype html><html lang="ko"><head>
<meta charset="utf-8"><title>관리자 대시보드</title>
<style>
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:24px;}
table{width:100%;border-collapse:collapse;}
th,td{padding:10px;border-bottom:1px solid #eee;text-align:left;}
th{background:#f8f8f8;}
.approved{color:green;font-weight:600;}
.pending{color:#c00;font-weight:600;}
button{padding:5px 10px;border:0;border-radius:6px;cursor:pointer;}
.approve{background:#0a7cff;color:white;}
.delete{background:#ff5252;color:white;}
.flash{background:#fff8d1;border:1px solid #f0e1a1;padding:10px;border-radius:8px;margin-bottom:12px;}
</style></head><body>
<h1>🛠 관리자 대시보드</h1>
<p><a href="{{ url_for('ip_page') }}">← 사용자 페이지로 돌아가기</a></p>
<form method="get" action="{{ url_for('export_csv') }}">
<button type="submit">📄 CSV 내보내기</button></form>

{% with messages = get_flashed_messages() %}
{% if messages %}
{% for m in messages %}
<div class="flash">{{ m }}</div>
{% endfor %}
{% endif %}
{% endwith %}

<table>
<thead><tr><th>고유번호</th><th>이름</th><th>부서</th><th>상태</th><th>IP</th><th>신청일</th><th>승인일</th><th>조치</th></tr></thead>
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
<form method="post" action="{{ url_for('approve_action', unique_id=r['unique_id']) }}"><button class="approve">승인</button></form>
{% endif %}
<form method="post" action="{{ url_for('delete_action', unique_id=r['unique_id']) }}"><button class="delete">삭제</button></form>
</td>
</tr>

<p>
  <a href="{{ url_for('ip_page') }}">← 사용자 페이지로 돌아가기</a>
  &nbsp;&nbsp;
  <a href="{{ url_for('admin_lounge') }}">💬 잡담방 관리</a>
</p>

{% endfor %}
</tbody></table></body></html>"""

LOGIN_PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>관리자 로그인</title></head>
<body><h3>관리자 로그인</h3>
{% with messages = get_flashed_messages() %}
{% if messages %}{% for m in messages %}<div style="background:#fff8d1;padding:8px;margin-bottom:8px;">{{m}}</div>{% endfor %}{% endif %}
{% endwith %}
<form method="post"><label>비밀번호</label><input type="password" name="password" required><button type="submit">로그인</button></form>
</body></html>"""

# ========================== DB 관련 ==========================
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = db()
    cur = con.cursor()

    # IP 신청 테이블 생성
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

    # 잡담방 메시지 테이블 생성
    cur.execute("""
        CREATE TABLE IF NOT EXISTS lounge_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            author TEXT NOT NULL,
            content TEXT NOT NULL,
            ip TEXT,
            created_at TEXT NOT NULL
        )
    """)

    con.commit()
    con.close()


# ========================== 함수 ==========================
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
    end = int(ipaddress.ip_address(POOL_END_IP))
    for i in range(start, end + 1):
        candidate = str(ipaddress.ip_address(i))
        if candidate not in used:
            return candidate
    return None

PWD_RULES_REGEX = re.compile(r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^\w\s]).{8,}$')
def valid_password_rule(pw: str) -> bool:
    return bool(PWD_RULES_REGEX.match(pw))

# ========================== 라우트 ==========================
@app.route("/")
def ip_page():
    return render_template_string(USER_PAGE, records=None,
                                  net=NETWORK_CIDR,
                                  start_ip=POOL_START_IP,
                                  end_ip=POOL_END_IP,
                                  year=datetime.datetime.now().year)

@app.route("/request", methods=["POST"])
def request_ip():
    unique_id = request.form.get("unique_id", "").strip()
    name = request.form.get("name", "").strip()
    dept = request.form.get("department", "").strip()
    password = request.form.get("password", "").strip()

    if not all([unique_id, name, dept, password]):
        flash("모든 항목을 입력해 주세요.")
        return redirect(url_for("ip_page"))

    if not valid_password_rule(password):
        flash("비밀번호는 최소 8자, 대문자 1개, 소문자 1개, 숫자 1개, 특수문자 1개를 포함해야 합니다.")
        return redirect(url_for("ip_page"))

    pw_hash = generate_password_hash(password)

    with lock:
        con = db()
        cur = con.cursor()
        cur.execute("SELECT * FROM ip_requests WHERE unique_id=?", (unique_id,))
        if cur.fetchone():
            flash("이미 신청된 고유번호입니다.")
            con.close()
            return redirect(url_for("ip_page"))

        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("INSERT INTO ip_requests (unique_id, name, department, password, status, requested_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (unique_id, name, dept, pw_hash, "대기중", now))
        con.commit()
        con.close()
        flash("신청이 완료되었습니다. 관리자가 승인 후 IP가 할당됩니다.")
    return redirect(url_for("ip_page"))

@app.route("/lookup")
def lookup():
    unique_id = request.args.get("unique_id", "").strip()
    password = request.args.get("password", "").strip()
    if not all([unique_id, password]):
        flash("고유번호와 비밀번호를 모두 입력하세요.")
        return redirect(url_for("ip_page"))

    con = db()
    cur = con.cursor()
    cur.execute("SELECT * FROM ip_requests WHERE unique_id=?", (unique_id,))
    row = cur.fetchone()
    con.close()

    if not row or not check_password_hash(row["password"], password):
        flash("잘못된 정보입니다.")
        return redirect(url_for("ip_page"))

    return render_template_string(USER_PAGE, records=[row],
                                  net=NETWORK_CIDR,
                                  start_ip=POOL_START_IP,
                                  end_ip=POOL_END_IP,
                                  year=datetime.datetime.now().year)

# ---------------- 관리자 ----------------
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        pw = request.form.get("password", "")
        if pw == ADMIN_PASSWORD:
            session["is_admin"] = True
            return redirect(url_for("admin"))
        flash("잘못된 비밀번호입니다.")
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
    cur.execute("SELECT * FROM ip_requests ORDER BY requested_at DESC")
    rows = cur.fetchall()
    con.close()
    return render_template_string(ADMIN_PAGE, records=rows)

#어드민 곤련 추가한것들임 ~~
# 관리자: 잡담방 목록 (삭제 버튼)
@app.route("/admin/lounge")
@admin_required
def admin_lounge():
    con = db()
    cur = con.cursor()
    cur.execute("SELECT id, author, content, ip, created_at FROM lounge_messages ORDER BY id DESC")
    rows = cur.fetchall()
    con.close()
    # 간단한 템플릿을 사용 (HTML을 더 꾸미셔도 됩니다)
    tpl = """
    <!doctype html><html lang="ko"><head><meta charset="utf-8"><title>잡담방 관리</title></head><body>
    <h1>잡담방 관리</h1>
    <p><a href='{{ url_for("admin") }}'>← 관리자 대시보드</a></p>
    <table border=1 cellpadding=6>
      <thead><tr><th>ID</th><th>작성자</th><th>내용</th><th>IP</th><th>작성시간</th><th>액션</th></tr></thead>
      <tbody>
      {% for r in rows %}
        <tr>
          <td>{{ r['id'] }}</td>
          <td>{{ r['author'] }}</td>
          <td style="max-width:400px;white-space:pre-wrap">{{ r['content'] }}</td>
          <td>{{ r['ip'] }}</td>
          <td>{{ r['created_at'] }}</td>
          <td>
            <form method="post" action="{{ url_for('admin_lounge_delete', msg_id=r['id']) }}" onsubmit="return confirm('삭제하시겠습니까?');">
              <button type="submit">삭제</button>
            </form>
          </td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
    </body></html>
    """
    return render_template_string(tpl, rows=rows)

# 관리자: 잡담방 메시지 삭제
@app.route("/admin/lounge/delete/<int:msg_id>", methods=["POST"])
@admin_required
def admin_lounge_delete(msg_id):
    con = db()
    cur = con.cursor()
    cur.execute("DELETE FROM lounge_messages WHERE id=?", (msg_id,))
    con.commit()
    con.close()
    flash(f"메시지 #{msg_id} 삭제되었습니다.")
    return redirect(url_for("admin_lounge"))




@app.route("/approve/<unique_id>", methods=["POST"])
@admin_required
def approve_action(unique_id):
    with lock:
        con = db()
        cur = con.cursor()
        cur.execute("SELECT * FROM ip_requests WHERE unique_id=?", (unique_id,))
        row = cur.fetchone()
        if not row:
            flash("해당 신청을 찾을 수 없습니다.")
            con.close()
            return redirect(url_for("admin"))

        if row["status"] == "승인됨":
            flash("이미 승인된 항목입니다.")
            con.close()
            return redirect(url_for("admin"))

        ip = get_next_free_ip()
        if not ip:
            flash("가용 IP가 없습니다.")
            con.close()
            return redirect(url_for("admin"))

        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cur.execute("UPDATE ip_requests SET ip=?, status='승인됨', approved_at=? WHERE unique_id=?", (ip, now, unique_id))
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
    flash(f"{unique_id} 삭제 완료")
    return redirect(url_for("admin"))

@app.route("/export_csv")
@admin_required
def export_csv():
    con = db()
    cur = con.cursor()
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

# ====================================================
if __name__ == "__main__":
    init_db()
    print("✅ 서버 실행 중: http://localhost:8080")
    app.run(host="0.0.0.0", port=8080, debug=True)
