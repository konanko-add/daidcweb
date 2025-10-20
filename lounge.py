# lounge.py
from flask import Blueprint, render_template_string, request, redirect, url_for, current_app
import sqlite3
from datetime import datetime
import os

lounge_bp = Blueprint("lounge", __name__, url_prefix="/lounge")

DB_PATH = os.environ.get("DB_PATH", "ipalloc.db")

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def ensure_table():
    con = db()
    cur = con.cursor()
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

TEMPLATE = """
<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>💬 사내 잡담방</title>
<style>
body {font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 24px; max-width: 720px;}
.card {border:1px solid #ddd; border-radius:12px; padding:20px; margin-bottom:18px;}
input, textarea {width:100%; padding:10px; border:1px solid #ccc; border-radius:8px;}
button {padding:10px 14px; border:0; border-radius:10px; background:#0a7cff; color:#fff; cursor:pointer; margin-top:8px;}
.message {border-bottom:1px solid #eee; padding:8px 0;}
.small {color:#666; font-size:13px;}
a.btn {display:inline-block; padding:6px 10px; background:#0a7cff; color:#fff; border-radius:8px; text-decoration:none;}
</style>
</head>
<body>
<h1>💬 잡담방</h1>
<p><a href="/">← 돌아가기</a></p>

<div class="card">
  <h3>메시지 남기기</h3>
  <form method="post" action="{{ url_for('lounge.post') }}">
    <input name="author" placeholder="이름" required>
    <textarea name="content" placeholder="메시지를 입력하세요" rows="3" required></textarea>
    <button type="submit">등록</button>
  </form>
</div>

<div class="card">
  <h3>최근 대화</h3>
  {% for m in messages %}
  <div class="message">
    <b>{{ m['author'] }}</b>: {{ m['content'] }}<br>
    <span class="small">{{ m['created_at'] }} · {{ m['ip'] or '' }}</span>
  </div>
  {% endfor %}
  {% if not messages %}
  <p class="small">아직 메시지가 없습니다.</p>
  {% endif %}
</div>

</body>
</html>
"""


@lounge_bp.route("/", methods=["GET"])
def index():
    con = db()
    cur = con.cursor()
    cur.execute("SELECT id, author, content, ip, created_at FROM lounge_messages ORDER BY id DESC LIMIT 200")
    rows = cur.fetchall()
    con.close()
    return render_template_string(TEMPLATE, messages=rows)

@lounge_bp.route("/post", methods=["POST"])
def post():
    author = request.form.get("author", "").strip()
    content = request.form.get("content", "").strip()
    if not author or not content:
        # 단순 처리: 필수 항목 누락시 다시 리스트로
        return redirect(url_for("lounge.index"))

    con = db()
    cur = con.cursor()
    cur.execute("INSERT INTO lounge_messages (author, content, ip, created_at) VALUES (?, ?, ?, ?)",
                (author, content, request.remote_addr, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    con.commit()
    con.close()
    return redirect(url_for("lounge.index"))
