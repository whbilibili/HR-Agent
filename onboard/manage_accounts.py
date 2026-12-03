import argparse
from contextlib import closing
from getpass import getpass
from pathlib import Path
import sqlite3

from server import ROLE_NAMES, ROOT, RequestError, connect, create_account, has_accounts, initialize


def main():
    parser = argparse.ArgumentParser(description='在本机维护初见 Onboard 账号')
    parser.add_argument('--data-dir', type=Path, default=ROOT / '.data', help='站点的本机数据目录')
    commands = parser.add_subparsers(dest='command', required=True)
    add = commands.add_parser('add', help='添加启用的账号')
    add.add_argument('account', help='登录账号')
    add.add_argument('--name', required=True, help='姓名')
    add.add_argument('--department', required=True, help='部门')
    add.add_argument('--role', choices=ROLE_NAMES, required=True, help='账号角色')
    for command, description in [('enable', '启用账号'), ('disable', '停用账号')]:
        change = commands.add_parser(command, help=description)
        change.add_argument('account', help='登录账号')
    args = parser.parse_args()

    database = args.data_dir / 'workspace.sqlite3'
    if not database.is_file():
        raise SystemExit('请先在网站中创建工作空间。')
    try:
        initialize(database)
        with closing(connect(database)) as db:
            if not has_accounts(db):
                raise SystemExit('请先在网站中创建工作空间。')
            if args.command == 'add':
                password = getpass('设置密码（至少 10 位）：')
                if password != getpass('再次输入密码：'):
                    raise SystemExit('两次输入的密码不一致。')
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    user = create_account(db, args.name, args.account, args.department, args.role, password)
                print(f'账号已创建（{ROLE_NAMES[user["role"]]}）。')
            else:
                enabled = args.command == 'enable'
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    user = db.execute(
                        'SELECT id, enabled FROM accounts WHERE account = ?', (args.account.strip(),)
                    ).fetchone()
                    if user is None:
                        raise SystemExit('没有找到这个登录账号。')
                    db.execute('UPDATE accounts SET enabled = ? WHERE id = ?', (enabled, user['id']))
                    if enabled and not user['enabled']:
                        db.execute('DELETE FROM account_sessions WHERE account_id = ?', (user['id'],))
                print('账号已启用。' if enabled else '账号已停用。')
    except RequestError as error:
        raise SystemExit(str(error)) from None
    except sqlite3.Error:
        raise SystemExit('暂时无法保存，请稍后重试。') from None


if __name__ == '__main__':
    main()
