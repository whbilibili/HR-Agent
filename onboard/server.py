import argparse
from contextlib import closing
import errno
import hashlib
import hmac
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import time
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
ADDRESS = '127.0.0.1'
SESSION_AGE = 7 * 24 * 60 * 60
COOKIE = 'onboard_session'
SYSTEM_ADMIN = 'system_admin'
EMPLOYEE = 'employee'
ROLE_NAMES = {
    EMPLOYEE: '员工',
    'hr_admin': 'HR 管理员',
    'product_ops': '产品运营',
    SYSTEM_ADMIN: '系统管理员',
}
PORTALS = {
    'employee': ('/employee', {EMPLOYEE}),
    'admin': ('/admin', ROLE_NAMES.keys() - {EMPLOYEE}),
}
PORTAL_ROLES = {path: roles for path, roles in PORTALS.values()}
ROLE_HOME = {role: path for path, roles in PORTALS.values() for role in roles}
LOGIN_ERROR = '账号或密码不正确，请重试。'
ACCOUNT_DISABLED = '你的账号已停用，请联系公司 HR 或系统管理员处理。'
ASSETS = {
    '/': ('index.html', 'text/html'),
    '/styles.css': ('styles.css', 'text/css'),
    '/app.js': ('app.js', 'text/javascript'),
}


def connect(database):
    db = sqlite3.connect(database)
    db.execute('PRAGMA foreign_keys = ON')
    db.row_factory = sqlite3.Row
    return db


def initialize(database):
    database.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(connect(database)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("""
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                account TEXT NOT NULL UNIQUE,
                department TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('employee', 'hr_admin', 'product_ops', 'system_admin')),
                enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                salt BLOB NOT NULL,
                password_hash BLOB NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS account_sessions (
                digest BLOB PRIMARY KEY,
                account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            )
        """)
        if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'administrator'").fetchone():
            db.execute("""
                INSERT INTO accounts (id, name, account, department, role, salt, password_hash)
                SELECT id, name, account, '未分配部门', ?, salt, password_hash FROM administrator
            """, (SYSTEM_ADMIN,))
            db.execute("""
                INSERT INTO account_sessions (digest, account_id, expires_at)
                SELECT sessions.digest, accounts.id, sessions.expires_at
                FROM sessions JOIN administrator ON administrator.id = 1
                JOIN accounts ON accounts.id = administrator.id
                WHERE sessions.expires_at > ?
            """, (int(time.time()),))
            db.execute('DROP TABLE sessions')
            db.execute('DROP TABLE administrator')


def password_hash(password, salt):
    return hashlib.scrypt(password.encode('utf-8'), salt=salt, n=16384, r=8, p=1)


def password_matches(row, password):
    if len(password) > 256:
        return False
    salt = row['salt'] if row is not None else bytes(16)
    expected = row['password_hash'] if row is not None else bytes(64)
    return hmac.compare_digest(expected, password_hash(password, salt)) and row is not None


def session_digest(token):
    return hashlib.sha256(token.encode()).digest()


def create_session(db, account_id):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute('DELETE FROM account_sessions WHERE expires_at <= ?', (now,))
    db.execute(
        'INSERT INTO account_sessions (digest, account_id, expires_at) VALUES (?, ?, ?)',
        (session_digest(token), account_id, now + SESSION_AGE),
    )
    return token


def public_user(row):
    return {
        'name': row['name'],
        'account': row['account'],
        'department': row['department'],
        'role': ROLE_NAMES[row['role']],
        'enabled': bool(row['enabled']),
        'home': ROLE_HOME[row['role']],
    }


class RequestError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def has_accounts(db):
    return db.execute('SELECT 1 FROM accounts LIMIT 1').fetchone() is not None


def new_credentials(password):
    if not 10 <= len(password) <= 256:
        raise RequestError(400, '密码需要 10 到 256 位。')
    salt = secrets.token_bytes(16)
    return salt, password_hash(password, salt)


def create_account(db, name, account, department, role, password):
    name, account, department = name.strip(), account.strip(), department.strip()
    if not name or not account or len(name) > 60 or len(account) > 80:
        raise RequestError(400, '请填写姓名和登录账号。姓名最多 60 字，账号最多 80 字。')
    if len(department) > 80 or role not in ROLE_NAMES:
        raise RequestError(400, '请填写有效的角色和部门。部门最多 80 字。')
    if db.execute('SELECT 1 FROM accounts WHERE account = ?', (account,)).fetchone():
        raise RequestError(409, '这个登录账号已存在。')
    salt, digest = new_credentials(password)
    cursor = db.execute("""
        INSERT INTO accounts (name, account, department, role, salt, password_hash)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (name, account, department or '未分配部门', role, salt, digest))
    return db.execute('SELECT * FROM accounts WHERE id = ?', (cursor.lastrowid,)).fetchone()


class OnboardHandler(BaseHTTPRequestHandler):
    def send_data(self, data, content_type, status=200, cookie=None):
        self.send_response(status)
        self.send_header('Content-Type', f'{content_type}; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if cookie is not None:
            max_age = SESSION_AGE if cookie else 0
            self.send_header('Set-Cookie', f'{COOKIE}={cookie}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}')
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, data, status=200, cookie=None):
        self.send_data(json.dumps(data, ensure_ascii=False).encode(), 'application/json', status, cookie)

    def check_host(self):
        if self.headers.get('Host') != self.server.host:
            raise RequestError(403, '请用启动文件打开初见 Onboard。')

    def get_session(self, db):
        cookies = SimpleCookie(self.headers.get('Cookie', ''))
        token = cookies.get(COOKIE)
        if not token:
            return None
        digest = session_digest(token.value)
        return db.execute(
            """
            SELECT accounts.*, account_sessions.digest AS session_digest
            FROM account_sessions
            JOIN accounts ON accounts.id = account_sessions.account_id
            WHERE account_sessions.digest = ? AND expires_at > ?
            """,
            (digest, int(time.time())),
        ).fetchone()

    def require_user(self, db, roles=None):
        user = self.get_session(db)
        if user is None:
            raise RequestError(401, '请先登录。')
        if not user['enabled']:
            raise RequestError(403, ACCOUNT_DISABLED)
        if roles is not None and user['role'] not in roles:
            raise RequestError(403, '你的账号没有访问权限。')
        return user

    def do_GET(self):
        path = self.path.partition('?')[0]
        try:
            self.check_host()
            if path in PORTAL_ROLES:
                with closing(connect(self.server.database)) as db:
                    self.require_user(db, PORTAL_ROLES[path])
                path = '/'
            if path in ASSETS:
                filename, content_type = ASSETS[path]
                self.send_data((ROOT / filename).read_bytes(), content_type)
            elif path == '/api/state':
                with closing(connect(self.server.database)) as db:
                    user = self.get_session(db)
                    state = {
                        'initialized': has_accounts(db),
                        'user': public_user(user) if user and user['enabled'] else None,
                    }
                self.send_json(state)
            elif path == '/api/health':
                self.send_json({'app': 'onboard'})
            else:
                self.send_json({'error': '没有找到这个页面。'}, 404)
        except RequestError as error:
            if path in PORTAL_ROLES:
                markup = f"""<!doctype html>
                <html lang="zh-CN"><head><meta charset="UTF-8">
                <meta name="viewport" content="width=device-width, initial-scale=1">
                <title>无法访问 · 初见 ONBOARD</title><link rel="stylesheet" href="/styles.css"></head>
                <body><main class="setup-shell"><div class="setup-card">
                <h1>无法访问</h1><p>{escape(str(error))}</p>
                <a class="secondary-button" href="/">返回首页</a>
                </div></main></body></html>"""
                self.send_data(markup.encode(), 'text/html', error.status)
            else:
                self.send_json({'error': str(error)}, error.status)

    def read_form(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 8192 or self.headers.get_content_type() != 'application/json':
                raise ValueError
            form = json.loads(self.rfile.read(length))
            if not isinstance(form, dict) or any(
                not isinstance(value, str) or any(0xD800 <= ord(char) <= 0xDFFF for char in value)
                for value in form.values()
            ):
                raise ValueError
            return form
        except ValueError:
            raise RequestError(400, '无法读取表单，请重试。') from None

    def do_POST(self):
        try:
            self.check_host()
            if self.headers.get('Origin') != f'http://{self.server.host}':
                raise RequestError(403, '请在初见 Onboard 页面内操作。')
            form = self.read_form()
            with closing(connect(self.server.database)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                data, cookie = self.update_account(db, form)
            self.send_json(data, cookie=cookie)
        except RequestError as error:
            self.send_json({'error': str(error)}, error.status)
        except sqlite3.Error:
            self.log_error('数据库操作失败')
            self.send_json({'error': '暂时无法保存，请稍后重试。'}, 500)

    def update_account(self, db, form):
        password = form.get('password', '')
        if self.path == '/api/setup':
            if has_accounts(db):
                raise RequestError(409, '工作空间已创建，请刷新页面后登录。')
            user = create_account(db, form.get('name', ''), form.get('account', ''), '', SYSTEM_ADMIN, password)
            return {'user': public_user(user)}, create_session(db, user['id'])

        if self.path == '/api/login':
            mode = PORTALS.get(form.get('mode', 'admin'))
            user = db.execute('SELECT * FROM accounts WHERE account = ?', (form.get('account', '').strip(),)).fetchone()
            if not password_matches(user, password) or not mode or user['role'] not in mode[1]:
                raise RequestError(401, LOGIN_ERROR)
            if not user['enabled']:
                raise RequestError(403, ACCOUNT_DISABLED)
            return {'user': public_user(user)}, create_session(db, user['id'])

        if self.path == '/api/logout':
            user = self.get_session(db)
            if user:
                db.execute('DELETE FROM account_sessions WHERE digest = ?', (user['session_digest'],))
            return {}, ''

        if self.path == '/api/password':
            user = self.require_user(db)
            if not password_matches(user, form.get('currentPassword', '')):
                raise RequestError(400, '当前密码不正确，请重试。')
            salt, digest = new_credentials(password)
            db.execute('UPDATE accounts SET salt = ?, password_hash = ? WHERE id = ?', (salt, digest, user['id']))
            db.execute('DELETE FROM account_sessions WHERE account_id = ?', (user['id'],))
            return {}, create_session(db, user['id'])

        raise RequestError(404, '没有找到这个操作。')


def open_browser(url):
    try:
        if os.name == 'nt':
            os.startfile(url)
        else:
            subprocess.run(['/usr/bin/open', url], check=True)
    except (OSError, subprocess.CalledProcessError):
        print(f'请在浏览器地址栏输入 {url}', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=4173)
    parser.add_argument('--data-dir', type=Path, default=ROOT / '.data')
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()

    os.umask(0o077)
    database = args.data_dir / 'workspace.sqlite3'
    try:
        server = ThreadingHTTPServer((ADDRESS, args.port), OnboardHandler)
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise SystemExit(f'无法启动初见 Onboard，系统未能开启本机服务（错误 {error.errno}）。') from None
        url = f'http://{ADDRESS}:{args.port}/'
        try:
            with urlopen(f'{url}api/health', timeout=1) as response:
                already_running = json.load(response) == {'app': 'onboard'}
        except (URLError, OSError, ValueError):
            already_running = False
        if args.open and already_running:
            open_browser(url)
            return
        raise SystemExit(f'无法启动初见 Onboard。请检查端口 {args.port} 是否被占用。') from None

    with server:
        initialize(database)
        server.database = database
        server.host = f'{ADDRESS}:{server.server_port}'
        url = f'http://{server.host}/'
        print(f'初见 Onboard 已启动，请在浏览器打开 {url}', flush=True)
        if args.open:
            open_browser(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
