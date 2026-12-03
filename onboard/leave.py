from collections import Counter
import csv
from datetime import datetime, timezone
import hmac
from io import StringIO
import json
import re
import secrets


IMPORT_COLUMNS = ('员工账号', '年度', '剩余年假（天）')
IMPORT_KEY = secrets.token_bytes(32)
IMPORT_LIMIT = 1024 * 1024


class LeaveError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS leave_entries (
            id INTEGER PRIMARY KEY,
            employee_id INTEGER NOT NULL REFERENCES accounts(id),
            year INTEGER NOT NULL CHECK (year BETWEEN 1900 AND 9999),
            delta INTEGER NOT NULL CHECK (delta != 0),
            reason TEXT NOT NULL CHECK (length(trim(reason)) BETWEEN 1 AND 300),
            created_at TEXT NOT NULL,
            actor_id INTEGER NOT NULL REFERENCES accounts(id)
        )
    """)
    db.execute('CREATE INDEX IF NOT EXISTS leave_entries_employee_year ON leave_entries(employee_id, year)')
    for operation in ('UPDATE', 'DELETE'):
        db.execute(f"""
            CREATE TRIGGER IF NOT EXISTS leave_entries_no_{operation.lower()}
            BEFORE {operation} ON leave_entries
            BEGIN SELECT RAISE(ABORT, 'leave entries are append-only'); END
        """)


def read_year(value):
    if not re.fullmatch(r'[0-9]{4}', value) or int(value) < 1900:
        raise LeaveError(400, '年度须为 1900 至 9999 之间的四位数字。')
    return int(value)


def read_days(value):
    value = value.strip()
    if not re.fullmatch(r'[+-]?[0-9]{1,7}(?:\.[0-9]{1,2})?', value):
        raise LeaveError(400, '天数不能为空，须填写数字，最多保留两位小数。')
    whole, _, fraction = value.lstrip('+-').partition('.')
    hundredths = int(whole) * 100 + int(fraction.ljust(2, '0'))
    return -hundredths if value.startswith('-') else hundredths


def days(value):
    magnitude = abs(value)
    return ('-' if value < 0 else '') + f'{magnitude // 100}.{magnitude % 100:02d}'.rstrip('0').rstrip('.')


def employees(db):
    return db.execute("SELECT id, name, account FROM accounts WHERE role = 'employee' ORDER BY name, account").fetchall()


def index(db):
    rows = db.execute("""
        SELECT accounts.id AS employee_id, accounts.name, accounts.account, leave_entries.year,
               sum(leave_entries.delta) AS balance, max(leave_entries.created_at) AS updated_at,
               count(*) AS entry_count
        FROM leave_entries JOIN accounts ON accounts.id = leave_entries.employee_id
        GROUP BY accounts.id, leave_entries.year
        ORDER BY leave_entries.year DESC, accounts.name, accounts.account
    """)
    current_year = datetime.now().year
    staff = [dict(row) for row in employees(db)]
    rows = [dict(row) for row in rows]
    known = {(row['employee_id'], row['year']) for row in rows}
    for employee in staff:
        if (employee['id'], current_year) not in known:
            rows.append({'employee_id': employee['id'], 'name': employee['name'], 'account': employee['account'],
                         'year': current_year, 'balance': 0, 'updated_at': None, 'entry_count': 0})
    rows.sort(key=lambda row: (-row['year'], row['name'], row['account']))
    return {
        'balances': [{**row, 'balance': days(row['balance'])} for row in rows],
        'employees': staff,
        'year': current_year,
    }


def history(db, employee_id, year):
    employee = db.execute("SELECT name, account FROM accounts WHERE id = ? AND role = 'employee'", (employee_id,)).fetchone()
    if employee is None:
        raise LeaveError(404, '没有找到该员工。')
    entries = db.execute("""
        SELECT reason, delta, created_at FROM leave_entries
        WHERE employee_id = ? AND year = ? ORDER BY id DESC
    """, (employee_id, year))
    return {'employee': dict(employee), 'year': year, 'entries': [
        {**dict(row), 'delta': days(row['delta'])} for row in entries
    ]}


def append_entry(db, employee_id, year, delta, reason, actor_id):
    now = datetime.now(timezone.utc).isoformat(timespec='microseconds')
    db.execute("""
        INSERT INTO leave_entries (employee_id, year, delta, reason, created_at, actor_id)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (employee_id, year, delta, reason, now, actor_id))


def adjust(db, form, actor_id):
    employee_id = form.get('employee_id', '')
    if not re.fullmatch(r'[1-9][0-9]{0,17}', employee_id) or not db.execute(
        "SELECT 1 FROM accounts WHERE id = ? AND role = 'employee'", (employee_id,)
    ).fetchone():
        raise LeaveError(400, '请选择员工。')
    year = read_year(form.get('year', '').strip())
    amount = read_days(form.get('days', ''))
    direction = form.get('direction')
    if amount <= 0 or direction not in ('add', 'subtract'):
        raise LeaveError(400, '请选择增加或减少，并填写大于 0 的天数。')
    reason = form.get('reason', '').strip()
    if not 1 <= len(reason) <= 300 or '\x00' in reason:
        raise LeaveError(400, '请填写调整原因，最多 300 字。')
    append_entry(db, int(employee_id), year, amount if direction == 'add' else -amount, reason, actor_id)


def preview(db, content):
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            text = content.decode('gb18030')
        except UnicodeDecodeError:
            raise LeaveError(400, '请将文件另存为 UTF-8 CSV 后重新上传。') from None
    available = {row['account']: row for row in employees(db)}
    totals = {(row['employee_id'], row['year']): (row['balance'], row['last_id']) for row in db.execute("""
        SELECT employee_id, year, sum(delta) AS balance, max(id) AS last_id
        FROM leave_entries GROUP BY employee_id, year
    """)}
    reader = csv.reader(StringIO(text, newline=''), strict=True)
    rows = []
    keys = Counter()
    try:
        header = tuple(cell.strip() for cell in next(reader, []))
        if header != IMPORT_COLUMNS:
            raise LeaveError(400, '表头须为员工账号、年度、剩余年假（天），请使用下载的模板。')
        line = reader.line_num + 1
        for cells in reader:
            if cells and (len(cells) != len(IMPORT_COLUMNS) or any(cell.strip() for cell in cells)):
                account, year_text, target_text = ([cell.strip() for cell in cells] + ['', '', ''])[:3]
                row = {'line': line, 'account': account, 'year': year_text, 'target': target_text, 'errors': []}
                if len(cells) != len(IMPORT_COLUMNS):
                    row['errors'].append('列数与模板不符。')
                employee = available.get(account)
                if employee is None:
                    row['errors'].append('员工账号为空或未找到。')
                try:
                    year = read_year(year_text)
                except LeaveError as error:
                    row['errors'].append(str(error))
                    year = None
                if employee is not None and year is not None:
                    key = (employee['id'], year)
                    keys[key] += 1
                    balance, last_id = totals.get(key, (0, None))
                    row.update(employee_id=employee['id'], name=employee['name'],
                               current=days(balance), last_id=last_id)
                    try:
                        target = read_days(target_text)
                    except LeaveError as error:
                        row['errors'].append(str(error))
                    else:
                        row.update(target=days(target), delta=target - balance, difference=days(target - balance))
                else:
                    try:
                        read_days(target_text)
                    except LeaveError as error:
                        row['errors'].append(str(error))
                rows.append(row)
                if len(rows) > 1000:
                    raise LeaveError(400, '每次最多导入 1000 行，请拆分文件。')
            line = reader.line_num + 1
    except csv.Error:
        raise LeaveError(400, 'CSV 格式有误，请检查引号和分隔符。') from None
    if not rows:
        raise LeaveError(400, '表格没有可校验的数据行。')
    for row in rows:
        if 'employee_id' in row and keys[(row['employee_id'], int(row['year']))] > 1:
            row['errors'].append('同一员工和年度在表格内重复。')
    return rows


def read_csv_upload(headers, stream):
    try:
        size = int(headers.get('Content-Length', '0'))
    except ValueError:
        size = 0
    if size <= 0 or headers.get_content_type() != 'text/csv':
        raise LeaveError(400, '请选择一个 CSV 文件。')
    if size > IMPORT_LIMIT:
        raise LeaveError(413, '文件超过 1 MB，请拆分后上传。')
    payload = stream.read(size)
    if len(payload) != size:
        raise LeaveError(400, '文件上传不完整，请重新上传。')
    return payload


def import_token(actor, content, rows):
    snapshot = json.dumps(rows, ensure_ascii=False, separators=(',', ':')).encode()
    return hmac.digest(IMPORT_KEY, actor['session_digest'] + content + b'\0' + snapshot, 'sha256').hex()


def import_balances(db, rows, actor_id):
    if any(row['errors'] for row in rows):
        raise LeaveError(400, '表格存在错误，请修正并重新预览。')
    changed = 0
    for row in rows:
        if row['delta']:
            append_entry(db, row['employee_id'], int(row['year']), row['delta'], '对账调整', actor_id)
            changed += 1
    return {'changed': changed, 'unchanged': len(rows) - changed}
