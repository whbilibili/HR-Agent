from contextlib import closing
from datetime import date
from email import policy as email_policy
from email.parser import BytesParser
from io import BytesIO
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import time
from xml.etree import ElementTree
from zipfile import ZipFile


CATEGORIES = ('公司制度', '入职指南', '报销制度', '请假制度', '部门制度', '福利保障')
EXTENSIONS = {'.pdf', '.docx', '.doc', '.txt', '.md'}
FILE_LIMIT = 20 * 1024 * 1024
PARSE_TIMEOUT = 60
FIELDS = 'id, name, category, department, version, effective_on, expires_on, filename, status, error, created_at'
WORD = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


class PolicyError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS policies (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            department TEXT REFERENCES departments(name),
            version TEXT NOT NULL,
            effective_on TEXT NOT NULL,
            expires_on TEXT,
            filename TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('queued', 'parsing', 'pending', 'failed', 'published', 'archived')),
            error TEXT NOT NULL DEFAULT '',
            blocks TEXT,
            parse_started INTEGER,
            created_at INTEGER NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS policy_files (
            policy_id INTEGER PRIMARY KEY REFERENCES policies(id) ON DELETE CASCADE,
            content BLOB NOT NULL
        )
    """)


def read_upload(headers, stream):
    try:
        size = int(headers.get('Content-Length', '0'))
    except ValueError:
        size = 0
    if size > FILE_LIMIT + 65536:
        raise PolicyError(413, '原件不能超过 20 MB。')
    if size <= 0 or headers.get_content_type() != 'multipart/form-data':
        raise PolicyError(400, '请通过上传表单选择原件。')
    boundary = headers.get_boundary()
    if not boundary or len(boundary) > 70 or not boundary.isascii():
        raise PolicyError(400, '无法读取上传表单。')
    payload = stream.read(size)
    if len(payload) != size:
        raise PolicyError(400, '文件上传不完整，请重试。')
    message = BytesParser(policy=email_policy.default).parsebytes(
        f'Content-Type: multipart/form-data; boundary="{boundary}"\r\n\r\n'.encode() + payload
    )
    fields = {}
    filename = ''
    document = b''
    for part in message.iter_parts():
        field = part.get_param('name', header='content-disposition')
        content = part.get_payload(decode=True)
        if not isinstance(content, bytes):
            raise PolicyError(400, '无法读取上传内容。')
        if field == 'file':
            filename = (part.get_filename() or '').replace('\\', '/').rsplit('/', 1)[-1]
            extension = Path(filename).suffix.lower()
            if extension not in EXTENSIONS:
                raise PolicyError(400, '请选择 PDF、Word、TXT 或 Markdown 文件。')
            document = content
        elif field in {'name', 'category', 'department', 'version', 'effective_on', 'expires_on'}:
            try:
                fields[field] = content.decode('utf-8').strip()
            except UnicodeDecodeError:
                raise PolicyError(400, '无法读取表单文字。') from None
    if not document or len(filename) > 255 or any(ord(character) < 32 for character in filename):
        raise PolicyError(400, '请选择有效的非空原件。')
    if len(document) > FILE_LIMIT:
        raise PolicyError(413, '原件不能超过 20 MB。')
    return fields, filename, document


def checked_date(value, label):
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise PolicyError(400, f'请填写有效的{label}。')


def insert(db, fields, filename, document):
    name, version = fields.get('name', ''), fields.get('version', '')
    for value, label, maximum in ((name, '制度名称', 100), (version, '版本号', 32)):
        if not value or len(value) > maximum or any(ord(character) < 32 for character in value):
            raise PolicyError(400, f'请填写{label}，最多 {maximum} 字。')
    category = fields.get('category')
    if category not in CATEGORIES:
        raise PolicyError(400, '请选择制度分类。')
    department = fields.get('department') or None
    if department and not db.execute('SELECT 1 FROM departments WHERE name = ?', (department,)).fetchone():
        raise PolicyError(400, '请选择一个现有部门。')
    effective = checked_date(fields.get('effective_on', ''), '生效日期')
    expiry = fields.get('expires_on') or None
    if expiry and checked_date(expiry, '失效日期') < effective:
        raise PolicyError(400, '失效日期须等于或晚于生效日期。')
    created = db.execute("""
        INSERT INTO policies (name, category, department, version, effective_on, expires_on, filename, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?)
    """, (name, category, department, version, effective, expiry, filename, int(time())))
    db.execute('INSERT INTO policy_files VALUES (?, ?)', (created.lastrowid, document))
    return created.lastrowid


def index(db):
    return {
        'documents': [dict(row) for row in db.execute(f'SELECT {FIELDS} FROM policies ORDER BY id DESC')],
        'categories': CATEGORIES,
        'departments': [dict(row) for row in db.execute('SELECT name, example FROM departments ORDER BY name')],
    }


def get(db, document_id, *, preview=False):
    columns = f'{FIELDS}, blocks' if preview else FIELDS
    row = db.execute(f'SELECT {columns} FROM policies WHERE id = ?', (document_id,)).fetchone()
    if row is None:
        raise PolicyError(404, '没有找到这份制度。')
    return serialize_document(row, preview)


def serialize_document(row, preview):
    result = dict(row)
    if preview:
        result['blocks'] = json.loads(result['blocks']) if result['blocks'] else []
    return result


def visible_policies(db, department, *, document_id=None, preview=False):
    today = date.today().isoformat()
    columns = f'{FIELDS}, blocks' if preview else FIELDS
    rows = db.execute(f"""
        SELECT {columns} FROM policies
        WHERE status = 'published'
          AND effective_on <= :today
          AND (expires_on IS NULL OR expires_on >= :today)
          AND (department IS NULL OR department = :department)
          AND (:document_id IS NULL OR id = :document_id)
        ORDER BY effective_on DESC, id DESC
    """, {'today': today, 'department': department, 'document_id': document_id})
    return [serialize_document(row, preview) for row in rows]


def visible_policy(db, department, document_id, *, preview=False):
    documents = visible_policies(db, department, document_id=document_id, preview=preview)
    if not documents:
        raise PolicyError(403, '这份制度当前不对你的账号开放。')
    return documents[0]


def original(db, document_id):
    return db.execute('SELECT content FROM policy_files WHERE policy_id = ?', (document_id,)).fetchone()['content']


def transition(db, document_id, action):
    document = get(db, document_id)
    transitions = {
        'retry': ({'failed'}, 'queued'),
        'publish': ({'pending', 'archived'}, 'published'),
        'archive': ({'published'}, 'archived'),
    }
    allowed, status = transitions[action]
    if document['status'] not in allowed:
        raise PolicyError(409, '制度状态已变化，请刷新后重试。')
    db.execute("UPDATE policies SET status = ?, error = '' WHERE id = ?", (status, document_id))


def word_text(element):
    pieces = []
    for node in element.iter():
        if node.tag == WORD + 't':
            pieces.append(node.text or '')
        elif node.tag == WORD + 'tab':
            pieces.append('\t')
        elif node.tag in (WORD + 'br', WORD + 'cr'):
            pieces.append('\n')
    return ''.join(pieces)


def parse_docx(content):
    with ZipFile(BytesIO(content)) as archive:
        item = archive.getinfo('word/document.xml')
        if item.file_size > FILE_LIMIT:
            raise ValueError('Word 正文过大，请拆分文档。')
        xml = archive.read(item)
    body = ElementTree.fromstring(xml).find(WORD + 'body')
    if body is None:
        raise ValueError('没有找到 Word 正文。')
    blocks = []
    for element in body:
        if element.tag == WORD + 'p':
            text = word_text(element)
            if text.strip():
                blocks.append({'type': 'text', 'text': text})
        elif element.tag == WORD + 'tbl':
            rows = [
                ['\n'.join(word_text(paragraph) for paragraph in cell.iter(WORD + 'p'))
                 for cell in row.findall(WORD + 'tc')]
                for row in element.findall(WORD + 'tr')
            ]
            if any(value.strip() for row in rows for value in row):
                blocks.append({'type': 'table', 'rows': rows})
    return blocks


def parse_legacy_word(content):
    converter = shutil.which('soffice') or shutil.which('libreoffice')
    with TemporaryDirectory() as folder:
        source = Path(folder) / 'policy.doc'
        source.write_bytes(content)
        if converter:
            subprocess.run([converter, f'-env:UserInstallation={(Path(folder) / "profile").as_uri()}',
                            '--headless', '--convert-to', 'docx', '--outdir', folder, str(source)],
                           capture_output=True, timeout=40)
            converted = source.with_suffix('.docx')
            if converted.is_file():
                return parse_docx(converted.read_bytes())
        if sys.platform == 'darwin' and Path('/usr/bin/textutil').is_file():
            result = subprocess.run(['/usr/bin/textutil', '-convert', 'docx', '-stdout', str(source)],
                                    capture_output=True, timeout=10)
            if result.returncode == 0 and result.stdout:
                return parse_docx(result.stdout)
    raise ValueError('无法转换旧版 .doc，请用 Word 另存为 .docx 后重新上传。')


def parse_pdf(content):
    try:
        import pdfplumber
    except ImportError:
        raise ValueError('PDF 解析组件未安装，请按项目说明安装后点击重试。') from None
    blocks = []
    with pdfplumber.open(BytesIO(content)) as document:
        for number, page in enumerate(document.pages, start=1):
            try:
                text = (page.extract_text(layout=True) or '').strip('\n')
                if text.strip():
                    blocks.append({'type': 'text', 'text': text, 'page': number})
                else:
                    blocks.append({'type': 'note', 'text': '此页未提取到文字，请检查是否需要文字识别。', 'page': number})
                for table in page.extract_tables():
                    rows = [[cell or '' for cell in row] for row in table]
                    if any(value.strip() for row in rows for value in row):
                        blocks.append({'type': 'table', 'rows': rows, 'page': number})
            finally:
                page.close()
    if not any(block['type'] != 'note' for block in blocks):
        raise ValueError('PDF 未提取到文字。扫描件请先做文字识别再上传。')
    return blocks


def parse_text(content):
    for encoding in ('utf-8-sig', 'utf-16', 'gb18030'):
        if encoding == 'utf-16' and not content.startswith((b'\xff\xfe', b'\xfe\xff')):
            continue
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if text.strip() and not any(ord(character) < 32 and character not in '\r\n\t\f' for character in text):
            return [{'type': 'text', 'text': text}]
    raise ValueError('未读到有效文字，请将文本另存为 UTF-8 格式后重新上传。')


def parse_document(extension, content):
    parsers = {'.pdf': parse_pdf, '.docx': parse_docx, '.doc': parse_legacy_word}
    blocks = parsers.get(extension, parse_text)(content)
    if not blocks:
        raise ValueError('未提取到文字或表格，请检查原件。')
    return blocks


class PolicyWorker:
    def __init__(self, database, connect):
        self.database = database
        self.connect = connect
        self.wake = Event()
        self.stop = Event()
        self.thread = Thread(target=self.run, name='policy-parser', daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()

    def claim(self):
        now = int(time())
        with closing(self.connect(self.database)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute("UPDATE policies SET status = 'queued' WHERE status = 'parsing' AND parse_started < ?",
                       (now - PARSE_TIMEOUT - 15,))
            job = db.execute("SELECT id, filename FROM policies WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
            if job is None:
                return None
            db.execute("UPDATE policies SET status = 'parsing', parse_started = ? WHERE id = ?", (now, job['id']))
        return job, now

    def run(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                task = self.claim()
                if task is not None:
                    self.process(*task)
                    continue
            except sqlite3.Error:
                print('制度解析队列暂时无法访问数据库。', file=sys.stderr, flush=True)
            self.wake.wait(2)

    def process(self, job, started):
        document_id = job['id']
        with closing(self.connect(self.database)) as db:
            content = original(db, document_id)
        try:
            result = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), Path(job['filename']).suffix.lower()],
                input=content, capture_output=True, timeout=PARSE_TIMEOUT,
            )
            data = json.loads(result.stdout)
        except subprocess.TimeoutExpired:
            data = {'error': '解析超时，请缩小文件或拆分后重试。'}
        except (ValueError, OSError):
            data = {'error': '解析程序未能读取原件，请重试。'}
        failed = 'error' in data
        with closing(self.connect(self.database)) as db, db:
            db.execute("""
                UPDATE policies SET status = ?, error = ?, blocks = ?, parse_started = NULL
                WHERE id = ? AND status = 'parsing' AND parse_started = ?
            """, ('failed' if failed else 'pending', data.get('error', ''),
                  None if failed else json.dumps(data['blocks'], ensure_ascii=False), document_id, started))


if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent / '.data' / 'policy-deps'))
    try:
        blocks = parse_document(sys.argv[1], sys.stdin.buffer.read())
        response = json.dumps({'blocks': blocks}, ensure_ascii=False).encode()
        if len(response) > FILE_LIMIT:
            raise ValueError('解析内容过长，请拆分文档后重新上传。')
    except ValueError as error:
        response = json.dumps({'error': str(error)}, ensure_ascii=False).encode()
    except Exception:
        response = json.dumps({'error': '无法解析原件，请检查文件格式、是否损坏或设有密码。'}, ensure_ascii=False).encode()
    sys.stdout.buffer.write(response)
