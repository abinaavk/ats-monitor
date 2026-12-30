"""Accounts from the server's own command line: the way back in when nobody can sign in, and a quick way to shut someone out.

    sudo python3 accounts_cli.py list
    sudo python3 accounts_cli.py reset-password [username]     the owner when no name is given; everyone signed in as them is signed out
    sudo python3 accounts_cli.py disable <username>            sign them out everywhere, revoke their API keys
    sudo python3 accounts_cli.py enable <username>
    sudo python3 accounts_cli.py api off                       turn off all API and MCP access (on again: in Settings)

Run it as the account the Monitor runs as (or root) and with the Monitor's own settings: it uses the database named by
ATS_SECURITY_DB, or --db PATH, or the one in this folder's instance/. The Monitor can keep running meanwhile.
"""
import argparse
import getpass
import os
import sqlite3
import sys


def _open(path):
    path = path or os.environ.get('ATS_SECURITY_DB') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'instance', 'security.sqlite3')
    if not os.path.isfile(path):
        raise SystemExit(f'There is no Monitor database at {path}. Give its path with --db (the Monitor\'s service file sets ATS_SECURITY_DB).')
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    return db


def main(argv=None, ask=getpass.getpass):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['list', 'reset-password', 'disable', 'enable', 'api'])
    parser.add_argument('name', nargs='?')
    parser.add_argument('--db')
    args = parser.parse_args(argv)
    import accounts
    import api_keys
    import security
    db = _open(args.db)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='accounts'").fetchone():
            raise SystemExit('Start the updated Monitor once first: this database has no accounts yet.')
        if args.action == 'list':
            for a in accounts.listing(db):
                print(f"{a['username']:<24}{'owner' if a['owner'] else a['role']:<8}{'turned off' if a['disabled'] else ''}")
            return 0
        if args.action == 'api':
            if args.name != 'off':
                raise SystemExit('Only "api off" works here. Turn it on in the Monitor, under Settings > API and MCP.')
            api_keys.set_enabled(db, False)
            print('API and MCP access is off.')
            return 0
        account = accounts.by_username(db, args.name)
        if not account:
            raise SystemExit(f'There is no account named {args.name}.')
        if args.action == 'reset-password':
            new = ask(f"New password for {account['username']}: ")
            if new != ask('Again: '):
                raise SystemExit('The two do not match. Nothing was changed.')
            if not accounts.good_password(new):
                raise SystemExit(accounts.PASSWORD_RULE + ' Nothing was changed.')
            accounts.set_password(db, account['id'], new, must_change=False)
            security.sign_out(db, account['id'])
            db.execute('DELETE FROM login_attempts')            # wrong tries must not keep the right password out
            print('Done. Sign in with the new password.')
        else:
            if account['owner']:
                raise SystemExit('The owner cannot be turned off.')
            db.execute('UPDATE accounts SET disabled=? WHERE id=?', (int(args.action == 'disable'), account['id']))
            if args.action == 'disable':
                accounts.cut_off(db, account['id'])
            print('Done.')
        return 0
    finally:
        db.commit()
        db.close()


if __name__ == '__main__':
    sys.exit(main())
