"""Optional loopback referee for the Android lab. Run with python -B authority.py."""

import argparse
import hashlib
import re
import secrets
import sqlite3
from contextlib import closing
from dataclasses import astuple, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


@dataclass
class State:
    gold: int = 30
    hp: int = 60
    energy: int = 10
    potions: int = 2
    level: int = 1
    stage: int = 0
    enemy: int = 0
    shards: int = 0

    def apply(self, action, roll):
        if self.stage == 3 or not 0 <= roll <= 5:
            return False
        safe = self.enemy == 0
        if action == 'explore' and safe and self.energy >= 2:
            self.energy -= 2
            self.enemy = 16 + self.stage * 12
        elif action == 'attack' and not safe and self.energy >= 1:
            self.energy -= 1
            self.enemy = max(0, self.enemy - (5 + self.level * 2 + roll))
            if self.enemy == 0:
                self.gold += 12 + self.stage * 6
                self.shards += 1
            else:
                self.hp -= 8 + self.stage * 2 - roll
                if self.hp <= 0:
                    self.hp, self.energy, self.enemy = 60, 10, 0
                    self.gold = max(0, self.gold - 8)
        elif action == 'rest' and safe and (self.hp < 60 or self.energy < 10):
            self.hp = min(60, self.hp + 15)
            self.energy = min(10, self.energy + 4)
        elif action == 'tick' and self.energy < 10:
            self.energy += 1
        elif action == 'escape' and not safe:
            self.enemy = 0
        elif action == 'buy' and safe and self.gold >= 8:
            self.gold -= 8
            self.potions += 1
        elif action == 'heal' and self.hp < 60 and self.potions > 0:
            self.potions -= 1
            self.hp = min(60, self.hp + 25)
        elif action == 'upgrade' and safe and self.level < 5 and self.gold >= 20:
            self.gold -= 20
            self.level += 1
        elif action == 'advance' and safe and self.shards >= 2:
            self.shards -= 2
            self.stage += 1
        else:
            return False
        return True

    def encode(self):
        return '|'.join(map(str, astuple(self)))


PLAY = re.compile(rb'([0-9a-f]{32})\|([1-9][0-9]{0,9})\|([a-z]{1,16})\|([0-5])')
DEFAULT_DB = Path(__file__).resolve().parent / 'Build/authority.sqlite3'


class Referee:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, seq INTEGER, action TEXT, roll INTEGER, state TEXT
                );
                CREATE TABLE IF NOT EXISTS audit (
                    id INTEGER PRIMARY KEY, utc TEXT DEFAULT CURRENT_TIMESTAMP,
                    session TEXT, seq INTEGER, action TEXT, roll INTEGER, result TEXT, state TEXT
                );
                CREATE INDEX IF NOT EXISTS audit_session_seq ON audit(session, seq);
            ''')

    def submit(self, path, body):
        if path == '/start' and body == b'':
            token, seq, action, roll = secrets.token_hex(16), 0, 'start', 0
        elif path == '/play' and (match := PLAY.fullmatch(body)):
            token, seq, action, roll = match[1].decode(), int(match[2]), match[3].decode(), int(match[4])
        else:
            return 400, 'invalid request'

        # Never store or log the reusable token. Serialize concurrent decisions and
        # commit the accepted state and its audit entry in the same transaction.
        key = hashlib.sha256(token.encode()).hexdigest()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if seq == 0:
                state = State().encode()
                db.execute('INSERT INTO sessions VALUES (?,?,?,?,?)', (key, seq, action, roll, state))
                status, result = 200, 'started'
            else:
                row = db.execute('SELECT seq, action, roll, state FROM sessions WHERE id=?', (key,)).fetchone()
                state = row[3] if row else None
                if not row:
                    status, result = 404, 'unknown session'
                elif row[:3] == (seq, action, roll):
                    status, result = 200, 'retry'
                elif seq != row[0] + 1:
                    status, result = 409, 'sequence conflict'
                else:
                    game = State(*map(int, state.split('|')))
                    if game.apply(action, roll):
                        state = game.encode()
                        db.execute('UPDATE sessions SET seq=?,action=?,roll=?,state=? WHERE id=?',
                                   (seq, action, roll, state, key))
                        status, result = 200, 'accepted'
                    else:
                        status, result = 409, 'illegal move'
            db.execute("INSERT INTO audit(utc,session,seq,action,roll,result,state) "
                       "VALUES (strftime('%Y-%m-%d %H:%M:%f','now'),?,?,?,?,?,?)",
                       (key, seq, action, roll, result, state))
        if status != 200:
            return status, result
        return 200, token if seq == 0 else f'{token}|{seq}|{action}|{roll}|{state}'


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def do_POST(self):
        lengths = self.headers.get_all('Content-Length', [])
        if ('Origin' in self.headers or 'Transfer-Encoding' in self.headers or len(lengths) > 1
                or not re.fullmatch(r'[0-9]{1,3}', self.headers.get('Content-Length', '0'))):
            self.send_error(400)
            return
        size = int(lengths[0]) if lengths else 0
        if size > 128:
            self.send_error(413)
            return
        body = self.rfile.read(size)
        if len(body) != size:
            self.send_error(400)
            return
        try:
            status, text = self.server.referee.submit(self.path, body)
        except sqlite3.Error:
            self.send_error(503)
            return
        data = text.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        pass  # Structured audit rows replace HTTP access logs.


def server(path, port=8765):
    referee = Referee(path)
    httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    httpd.referee = referee
    return httpd


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    with server(args.db) as httpd:
        print(f'Listening on http://127.0.0.1:8765, audit database {args.db}', flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
