import argparse
from collections import Counter
from contextlib import closing
import csv
import errno
import hashlib
import hmac
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import time
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import urlopen

import policies
import leave

ROOT = Path(__file__).resolve().parent
ADDRESS = '127.0.0.1'
SESSION_AGE = 7 * 24 * 60 * 60
COOKIE = 'onboard_session'
SYSTEM_ADMIN = 'system_admin'
EMPLOYEE = 'employee'
HR_ADMIN = 'hr_admin'
ROLE_NAMES = {
    EMPLOYEE: '员工',
    HR_ADMIN: 'HR 管理员',
    'product_ops': '产品运营',
    SYSTEM_ADMIN: '系统管理员',
}
PORTALS = {
    'employee': ('/employee', {EMPLOYEE}),
    'admin': ('/admin', ROLE_NAMES.keys() - {EMPLOYEE}),
}
EMPLOYEE_MANAGERS = {HR_ADMIN, SYSTEM_ADMIN}
EMPLOYEE_PAGE = '/admin/employees'
ORGANIZATION_PAGE = '/organization'
POLICY_PAGE = '/admin/policies'
POLICY_CENTER_PAGE = '/employee/policies'
LEAVE_PAGE = '/admin/leave'
LEAVE_HISTORY_PATH = re.compile(r'/api/leave/history/([1-9][0-9]{0,17})/([0-9]{4})')
POLICY_ROLES = {HR_ADMIN, SYSTEM_ADMIN}
POLICY_ITEM_PATH = re.compile(r'/api/policies/([1-9][0-9]{0,17})(?:/(original|retry|publish|archive))?')
POLICY_CENTER_ITEM_PATH = re.compile(r'/api/policy-center/([1-9][0-9]{0,17})(?:/(original))?')
PAGE_ROLES = {path: roles for path, roles in PORTALS.values()}
PAGE_ROLES[EMPLOYEE_PAGE] = EMPLOYEE_MANAGERS
PAGE_ROLES[ORGANIZATION_PAGE] = ROLE_NAMES.keys()
PAGE_ROLES[POLICY_PAGE] = POLICY_ROLES
PAGE_ROLES[POLICY_CENTER_PAGE] = {EMPLOYEE}
PAGE_ROLES[LEAVE_PAGE] = EMPLOYEE_MANAGERS
ROLE_HOME = {role: path for path, roles in PORTALS.values() for role in roles}
UNASSIGNED_DEPARTMENT = '未分配部门'
EXAMPLE_DEPARTMENTS = ('产品部', '技术部', '销售部', '财务部', '人力资源部')
IMPORT_COLUMNS = ('姓名', '员工编号', '部门', '角色')
IMPORT_LIMIT = 1024 * 1024
IMPORT_ROW_LIMIT = 1000
IMPORT_KEY = secrets.token_bytes(32)
IMPORT_TEMPLATE = '/api/employees/import/template'
IMPORT_PREVIEW = '/api/employees/import/preview'
IMPORT_CONFIRM = '/api/employees/import/confirm'
LOGIN_ERROR = '账号或密码不正确，请重试。'
ACCOUNT_DISABLED = '你的账号已停用，请联系公司 HR 或系统管理员处理。'
ASSETS = {
    '/': ('index.html', 'text/html'),
    '/styles.css': ('styles.css', 'text/css'),
    '/app.js': ('app.js', 'text/javascript'),
    '/policy-library.js': ('policy-library.js', 'text/javascript'),
    '/policy-center.js': ('policy-center.js', 'text/javascript'),
    '/leave-management.js': ('leave-management.js', 'text/javascript'),
    '/vendor/bootstrap/bootstrap.min.css': ('vendor/bootstrap/bootstrap.min.css', 'text/css'),
    '/vendor/bootstrap/bootstrap.bundle.min.js': ('vendor/bootstrap/bootstrap.bundle.min.js', 'text/javascript'),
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
        db.execute("""
            CREATE TABLE IF NOT EXISTS departments (
                name TEXT PRIMARY KEY NOT NULL,
                example INTEGER NOT NULL DEFAULT 0 CHECK (example IN (0, 1))
            )
        """)
        db.execute("""
            INSERT OR IGNORE INTO departments (name)
            SELECT DISTINCT department FROM accounts WHERE department != ?
        """, (UNASSIGNED_DEPARTMENT,))
        db.executemany(
            'INSERT OR IGNORE INTO departments (name, example) VALUES (?, 1)',
            [(name,) for name in EXAMPLE_DEPARTMENTS],
        )
        policies.initialize(db)
        leave.initialize(db)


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
        'canManageEmployees': row['role'] in EMPLOYEE_MANAGERS,
        'canManagePolicies': row['role'] in POLICY_ROLES,
        'canManageLeave': row['role'] in EMPLOYEE_MANAGERS,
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


def employee_profile(form):
    name = form.get('name', '').strip()
    department = form.get('department', '').strip()
    if not name or len(name) > 60:
        raise RequestError(400, '请填写姓名，最多 60 字。')
    if not department or len(department) > 80:
        raise RequestError(400, '请选择或填写部门，最多 80 字。')
    return name, department


def remember_department(db, department):
    if department != UNASSIGNED_DEPARTMENT:
        db.execute('INSERT OR IGNORE INTO departments (name) VALUES (?)', (department,))


def create_account(db, name, account, department, role, password, *, enabled=True):
    name, account, department = name.strip(), account.strip(), department.strip()
    if not name or not account or len(name) > 60 or len(account) > 80:
        raise RequestError(400, '请填写姓名和登录账号。姓名最多 60 字，账号最多 80 字。')
    if len(department) > 80 or role not in ROLE_NAMES:
        raise RequestError(400, '请填写有效的角色和部门。部门最多 80 字。')
    if db.execute('SELECT 1 FROM accounts WHERE account = ?', (account,)).fetchone():
        raise RequestError(409, '这个登录账号已存在。')
    salt, digest = new_credentials(password)
    department = department or UNASSIGNED_DEPARTMENT
    cursor = db.execute("""
        INSERT INTO accounts (name, account, department, role, enabled, salt, password_hash)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (name, account, department, role, enabled, salt, digest))
    remember_department(db, department)
    return db.execute('SELECT * FROM accounts WHERE id = ?', (cursor.lastrowid,)).fetchone()


def update_account_access(db, user, enabled, password=''):
    if password:
        salt, digest = new_credentials(password)
        db.execute('UPDATE accounts SET salt = ?, password_hash = ? WHERE id = ?', (salt, digest, user['id']))
    if enabled and (password or not user['enabled']):
        db.execute('DELETE FROM account_sessions WHERE account_id = ?', (user['id'],))
    db.execute('UPDATE accounts SET enabled = ? WHERE id = ?', (enabled, user['id']))


def staff_roles(actor):
    if actor['role'] == SYSTEM_ADMIN:
        return ROLE_NAMES
    return {EMPLOYEE: ROLE_NAMES[EMPLOYEE]}


def read_employee_rows(content):
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            text = content.decode('gb18030')
        except UnicodeDecodeError:
            raise RequestError(400, '无法读取文件，请另存为 CSV 后重试。') from None

    reader = csv.reader(StringIO(text, newline=''), strict=True)
    rows = []
    try:
        headers = [label.strip() for label in next(reader, [])]
        if len(headers) != len(IMPORT_COLUMNS) or set(headers) != set(IMPORT_COLUMNS):
            raise RequestError(400, '表头应包含姓名、员工编号、部门、角色，请使用下载的模板。')
        fields = ('name', 'account', 'department', 'role')
        columns = dict(zip(IMPORT_COLUMNS, fields))
        line_number = reader.line_num + 1
        for cells in reader:
            values = [cell.strip() for cell in cells]
            if any(values):
                row = dict.fromkeys(fields, '')
                row.update((columns[header], value) for header, value in zip(headers, values))
                row['line'] = line_number
                row['errors'] = [] if len(values) == len(headers) else ['列数与表头不一致。']
                rows.append(row)
                if len(rows) > IMPORT_ROW_LIMIT:
                    raise RequestError(400, f'每次最多导入 {IMPORT_ROW_LIMIT} 行，请拆分文件。')
            line_number = reader.line_num + 1
    except csv.Error:
        raise RequestError(400, 'CSV 格式有误，请检查引号和分隔符后重试。') from None
    if not rows:
        raise RequestError(400, '表格里没有员工记录。')
    return rows


def validate_employee_rows(db, actor, rows):
    role_codes = {label: code for code, label in ROLE_NAMES.items()}
    allowed_roles = staff_roles(actor)
    existing = {record['account'] for record in db.execute('SELECT account FROM accounts')}
    counts = Counter(row['account'] for row in rows)
    for row in rows:
        errors = row['errors']
        for field, label, maximum in [('name', '姓名', 60), ('account', '员工编号', 80), ('department', '部门', 80)]:
            value = row[field]
            if not value:
                errors.append(f'{label}为空。')
            elif len(value) > maximum or any(character in value for character in '\r\n\x00'):
                errors.append(f'{label}最多 {maximum} 字，且须为单行文本。')
        if row['account']:
            if counts[row['account']] > 1:
                errors.append('员工编号在表格内重复。')
            if row['account'] in existing:
                errors.append('员工编号已存在。')
        role = role_codes.get(row['role'])
        if role is None:
            errors.append('角色不合法，请填写角色的中文名称。')
        elif role not in allowed_roles:
            errors.append('你没有权限导入该角色。')
        row['roleCode'] = role
    return rows


class OnboardHandler(BaseHTTPRequestHandler):
    def send_data(self, data, content_type, status=200, cookie=None, attachment=None):
        self.send_response(status)
        self.send_header('Content-Type', f'{content_type}; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if attachment:
            self.send_header('Content-Disposition', f"attachment; filename*=UTF-8''{quote(attachment, safe='')}")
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
            if path in PAGE_ROLES:
                with closing(connect(self.server.database)) as db:
                    self.require_user(db, PAGE_ROLES[path])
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
            elif path == '/api/employees':
                with closing(connect(self.server.database)) as db:
                    self.send_json(self.list_employees(db))
            elif path == '/api/organization':
                with closing(connect(self.server.database)) as db:
                    self.require_user(db)
                    self.send_json(self.list_organization(db))
            elif path == '/api/policies':
                with closing(connect(self.server.database)) as db:
                    self.require_user(db, POLICY_ROLES)
                    self.send_json(policies.index(db))
            elif path == '/api/policy-center':
                with closing(connect(self.server.database)) as db, db:
                    db.execute('BEGIN')
                    user = self.require_user(db, {EMPLOYEE})
                    index = {'documents': policies.visible_policies(db, user['department']), 'categories': policies.CATEGORIES}
                self.send_json(index)
            elif path == '/api/leave':
                with closing(connect(self.server.database)) as db:
                    self.require_user(db, EMPLOYEE_MANAGERS)
                    self.send_json(leave.index(db))
            elif match := LEAVE_HISTORY_PATH.fullmatch(path):
                with closing(connect(self.server.database)) as db:
                    self.require_user(db, EMPLOYEE_MANAGERS)
                    self.send_json(leave.history(db, int(match[1]), leave.read_year(match[2])))
            elif path == '/api/leave/import/template':
                with closing(connect(self.server.database)) as db:
                    self.require_user(db, EMPLOYEE_MANAGERS)
                content = (','.join(leave.IMPORT_COLUMNS) + '\r\n').encode('utf-8-sig')
                self.send_data(content, 'text/csv', attachment='leave-balance-template.csv')
            elif match := POLICY_CENTER_ITEM_PATH.fullmatch(path):
                self.get_policy(int(match[1]), match[2], employee_center=True)
            elif match := POLICY_ITEM_PATH.fullmatch(path):
                self.get_policy(int(match[1]), match[2])
            elif path == IMPORT_TEMPLATE:
                with closing(connect(self.server.database)) as db:
                    self.require_user(db, EMPLOYEE_MANAGERS)
                content = (','.join(IMPORT_COLUMNS) + '\r\n').encode('utf-8-sig')
                self.send_data(content, 'text/csv', attachment='employee-import-template.csv')
            elif path == '/api/health':
                self.send_json({'app': 'onboard'})
            else:
                self.send_json({'error': '没有找到这个页面。'}, 404)
        except (RequestError, policies.PolicyError, leave.LeaveError) as error:
            if path in PAGE_ROLES:
                markup = f"""<!doctype html>
                <html lang="zh-CN"><head><meta charset="UTF-8">
                <meta name="viewport" content="width=device-width, initial-scale=1">
                <title>无法访问 · 初见 ONBOARD</title>
                <link rel="stylesheet" href="/vendor/bootstrap/bootstrap.min.css">
                <link rel="stylesheet" href="/styles.css"></head>
                <body><main class="setup-shell"><div class="setup-card">
                <h1>无法访问</h1><p>{escape(str(error))}</p>
                <a class="btn btn-outline-secondary" href="/">返回首页</a>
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
            if self.path in (IMPORT_PREVIEW, IMPORT_CONFIRM):
                self.import_employees()
                return
            if self.path == '/api/policies/upload':
                self.upload_policy()
                return
            if self.path == '/api/leave/import/preview':
                self.leave_import(False)
                return
            if self.path == '/api/leave/import/confirm':
                self.leave_import(True)
                return
            form = self.read_form()
            with closing(connect(self.server.database)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                data, cookie = self.update_account(db, form)
            if POLICY_ITEM_PATH.fullmatch(self.path):
                self.server.policy_worker.wake.set()
            self.send_json(data, cookie=cookie)
        except (RequestError, policies.PolicyError, leave.LeaveError) as error:
            self.send_json({'error': str(error)}, error.status)
        except sqlite3.Error:
            self.log_error('数据库操作失败')
            self.send_json({'error': '暂时无法保存，请稍后重试。'}, 500)

    def leave_import(self, confirming):
        with closing(connect(self.server.database)) as db:
            self.require_user(db, EMPLOYEE_MANAGERS)
        content = leave.read_csv_upload(self.headers, self.rfile)
        with closing(connect(self.server.database)) as db, db:
            db.execute('BEGIN IMMEDIATE' if confirming else 'BEGIN')
            actor = self.require_user(db, EMPLOYEE_MANAGERS)
            rows = leave.preview(db, content)
            token = leave.import_token(actor, content, rows)
            if confirming:
                supplied = self.headers.get('X-Onboard-Leave-Preview', '')
                if not re.fullmatch('[a-f0-9]{64}', supplied):
                    raise leave.LeaveError(400, '请先重新预览此文件，再确认导入。')
                if not hmac.compare_digest(supplied, token):
                    raise leave.LeaveError(409, '文件或余额已发生变化，请重新预览。')
                result = leave.import_balances(db, rows, actor['id'])
            else:
                result = {'previewToken': token, 'passed': sum(not row['errors'] for row in rows),
                          'failed': sum(bool(row['errors']) for row in rows)}
        self.send_json({**result, 'rows': rows})

    def get_policy(self, document_id, action, *, employee_center=False):
        with closing(connect(self.server.database)) as db, db:
            db.execute('BEGIN')
            roles = {EMPLOYEE} if employee_center else POLICY_ROLES if action is None else None
            user = self.require_user(db, roles)
            if action not in (None, 'original'):
                raise RequestError(404, '没有找到这个页面。')
            if employee_center or user['role'] not in POLICY_ROLES:
                document = policies.visible_policy(db, user['department'], document_id, preview=action is None)
            else:
                document = policies.get(db, document_id, preview=action is None)
            if action is None:
                content = None
            else:
                content = policies.original(db, document_id)
        if action is None:
            self.send_json(document)
        else:
            self.send_data(content, 'application/octet-stream', attachment=document['filename'])

    def upload_policy(self):
        with closing(connect(self.server.database)) as db:
            self.require_user(db, POLICY_ROLES)
        fields, filename, content = policies.read_upload(self.headers, self.rfile)
        with closing(connect(self.server.database)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            self.require_user(db, POLICY_ROLES)
            document_id = policies.insert(db, fields, filename, content)
        self.server.policy_worker.wake.set()
        self.send_json({'id': document_id, 'status': 'queued'}, status=201)

    def import_employees(self):
        confirming = self.path == IMPORT_CONFIRM
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            length = 0
        if length <= 0 or self.headers.get_content_type() != 'text/csv':
            raise RequestError(400, '请选择一个 CSV 文件。')
        if length > IMPORT_LIMIT:
            raise RequestError(413, '文件超过 1 MB，请拆分后上传。')

        with closing(connect(self.server.database)) as db, db:
            actor = self.require_user(db, EMPLOYEE_MANAGERS)
            content = self.rfile.read(length)
            if len(content) != length:
                raise RequestError(400, '文件上传不完整，请重新上传。')
            token = hmac.digest(IMPORT_KEY, actor['session_digest'] + content, 'sha256').hex()
            if confirming:
                submitted = self.headers.get('X-Onboard-Import-Preview', '').encode('latin-1')
                if not hmac.compare_digest(token.encode('ascii'), submitted):
                    raise RequestError(400, '请先重新预览此文件，再确认导入。')
                db.execute('BEGIN IMMEDIATE')
                actor = self.require_user(db, EMPLOYEE_MANAGERS)
            rows = validate_employee_rows(db, actor, read_employee_rows(content))
            passed = sum(not row['errors'] for row in rows)
            if confirming:
                for row in rows:
                    if not row['errors']:
                        create_account(db, row['name'], row['account'], row['department'], row['roleCode'],
                                       secrets.token_urlsafe(24), enabled=False)
                result = {'imported': passed, 'skipped': len(rows) - passed}
            else:
                result = {'previewToken': token, 'passed': passed, 'failed': len(rows) - passed}
        self.send_json({**result, 'rows': rows})

    def update_account(self, db, form):
        if self.path == '/api/leave/adjust':
            actor = self.require_user(db, EMPLOYEE_MANAGERS)
            leave.adjust(db, form, actor['id'])
            return {}, None
        match = POLICY_ITEM_PATH.fullmatch(self.path)
        if match and match[2] in {'retry', 'publish', 'archive'}:
            self.require_user(db, POLICY_ROLES)
            policies.transition(db, int(match[1]), match[2])
            return {}, None
        if self.path in ('/api/employees', '/api/employees/edit'):
            return self.save_employee(db, form), None
        if self.path == '/api/organization/departments':
            self.require_user(db, EMPLOYEE_MANAGERS)
            self.create_department(db, form.get('name', '').strip())
            return {}, None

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

    def list_organization(self, db):
        departments = {
            row['name']: {**dict(row), 'members': []}
            for row in db.execute('SELECT name, example FROM departments ORDER BY name')
        }
        members = db.execute('SELECT name, department FROM accounts WHERE enabled = 1 ORDER BY name COLLATE NOCASE, id')
        for member in members:
            department = member['department'] or UNASSIGNED_DEPARTMENT
            group = departments.setdefault(department, {'name': department, 'example': 0, 'members': []})
            group['members'].append(member['name'])
        return {'departments': list(departments.values())}

    def create_department(self, db, name):
        if not name or len(name) > 80 or any(character in name for character in '\r\n\x00'):
            raise RequestError(400, '请填写部门名称，最多 80 字，且须为单行文本。')
        if name == UNASSIGNED_DEPARTMENT or db.execute('SELECT 1 FROM departments WHERE name = ?', (name,)).fetchone():
            raise RequestError(409, '这个部门名称已存在。')
        remember_department(db, name)

    def list_employees(self, db):
        actor = self.require_user(db, EMPLOYEE_MANAGERS)
        roles = staff_roles(actor)
        placeholders = ', '.join('?' for role in roles)
        employees = db.execute(f"""
            SELECT id, name, account, department, role, enabled
            FROM accounts WHERE role IN ({placeholders})
            ORDER BY name COLLATE NOCASE, account COLLATE NOCASE
        """, tuple(roles))
        departments = db.execute('SELECT name, example FROM departments ORDER BY name')
        return {
            'employees': [
                {**dict(row), 'id': str(row['id']), 'role': ROLE_NAMES[row['role']], 'enabled': bool(row['enabled'])}
                for row in employees
            ],
            'departments': [dict(row) for row in departments],
            'roles': roles,
        }

    def save_employee(self, db, form):
        actor = self.require_user(db, EMPLOYEE_MANAGERS)
        roles = staff_roles(actor)
        password = form.get('password', '')
        if self.path == '/api/employees':
            role = form.get('role', '')
            if role not in roles:
                raise RequestError(403, '你没有权限新增该角色。')
            name, department = employee_profile(form)
            account = form.get('account', '').strip()
            if not account or len(account) > 80:
                raise RequestError(400, '请填写员工编号，最多 80 字。')
            create_account(db, name, account, department, role, password)
            return {}

        target = db.execute('SELECT id, role, enabled FROM accounts WHERE id = ?', (form.get('id', ''),)).fetchone()
        if target is None or target['role'] not in roles:
            raise RequestError(404, '没有找到可编辑的员工。')
        if 'account' in form or 'role' in form:
            raise RequestError(400, '员工编号和角色不能修改。')
        name, department = employee_profile(form)
        status = form.get('enabled')
        if status not in ('true', 'false'):
            raise RequestError(400, '请选择账号状态。')
        enabled = status == 'true'
        update_account_access(db, target, enabled, password)
        db.execute('UPDATE accounts SET name = ?, department = ? WHERE id = ?', (name, department, target['id']))
        remember_department(db, department)
        if target['id'] != actor['id']:
            return {}
        if not enabled or password:
            return {'sessionEnded': True}
        return {'user': public_user(db.execute('SELECT * FROM accounts WHERE id = ?', (actor['id'],)).fetchone())}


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
        server.policy_worker = policies.PolicyWorker(database, connect)
        server.host = f'{ADDRESS}:{server.server_port}'
        url = f'http://{server.host}/'
        print(f'初见 Onboard 已启动，请在浏览器打开 {url}', flush=True)
        if args.open:
            open_browser(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.policy_worker.close()


if __name__ == '__main__':
    main()
