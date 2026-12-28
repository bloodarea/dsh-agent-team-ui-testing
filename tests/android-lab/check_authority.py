"""Offline referee tests with a temporary database and a loopback-only port."""

import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from authority import State, server


@contextmanager
def running(path):
    with server(path, 0) as httpd:
        thread = Thread(target=httpd.serve_forever, args=(0.02,))
        thread.start()

        def post(route, data=''):
            with closing(HTTPConnection(*httpd.server_address, timeout=4)) as conn:
                conn.request('POST', route, body=data.encode())
                reply = conn.getresponse()
                return reply.status, reply.read().decode()
        try:
            yield post
        finally:
            httpd.shutdown()
            thread.join()


class Checks(unittest.TestCase):
    def test_protocol(self):
        with TemporaryDirectory() as temp:
            db = Path(temp) / 'game.db'
            with running(db) as post:
                self.assertEqual(post('/start', 'junk')[0], 400)
                code, token = post('/start')
                self.assertEqual(code, 200)
                self.assertRegex(token, '^[a-f0-9]{32}$')
                self.assertEqual(post('/play', '0' * 32 + '|1|buy|0')[0], 404)
                for invalid in ('1|attack|6', '1|buy|0|500', '1|attack|0\n', '-1|rest|1'):
                    self.assertEqual(post('/play', f'{token}|{invalid}')[0], 400)
                self.assertEqual(post('/play', f'{token}|1|attack|0')[0], 409)
                self.assertEqual(post('/play', f'{token}|2|explore|0')[0], 409)
                first = f'{token}|1|explore|1'
                expected = (200, first + '|30|60|8|2|1|0|16|0')
                with ThreadPoolExecutor(max_workers=4) as pool:
                    self.assertEqual(list(pool.map(lambda _: post('/play', first), range(4))), [expected] * 4)
            with running(db) as post:
                self.assertEqual(post('/play', first), expected)
                self.assertEqual(post('/play', f'{token}|1|explore|2')[0], 409)
                attack = f'{token}|2|attack|5'
                self.assertEqual(post('/play', attack), (200, attack + '|30|57|7|2|1|0|4|0'))
                self.assertEqual(post('/play', first)[0], 409)
                self.assertNotEqual(post('/start')[1], token)
            with closing(sqlite3.connect(db)) as conn:
                counts = dict(conn.execute('SELECT result,COUNT(*) FROM audit GROUP BY result'))
                utc, = conn.execute('SELECT utc FROM audit LIMIT 1').fetchone()
                self.assertRegex(utc, r'\d\d:\d\d:\d\d\.\d{3}$')
                self.assertEqual(counts, {'started': 2, 'accepted': 2, 'retry': 4, 'illegal move': 1,
                                          'sequence conflict': 3, 'unknown session': 1})
                self.assertNotIn(token, ''.join(conn.iterdump()))

    def test_adventure(self):
        game = State()
        for stage in range(3):
            for _ in range(2):
                self.assertTrue(game.apply('explore', 0))
                self.assertEqual(game.enemy, 16 + 12 * stage)
                self.assertFalse(game.apply('advance', 0))
                while game.enemy:
                    self.assertTrue(game.apply('attack', 5))
                self.assertTrue(game.apply('rest', 0))
            self.assertTrue(game.apply('advance', 0))
        # One rest per encounter offsets four energy. Later stages cost five and six.
        self.assertEqual(game.encode(), '138|48|4|2|1|3|0|0')
        for action in ('explore', 'upgrade', 'buy', 'heal', 'advance', 'rest'):
            self.assertFalse(game.apply(action, 0))

    def test_resources_and_defeat(self):
        game = State()
        for action in ('rest', 'tick', 'heal', 'attack', 'escape', 'advance', 'unknown'):
            self.assertFalse(game.apply(action, 0))
        for action in ('upgrade', 'buy', 'explore', 'attack', 'heal', 'tick', 'escape'):
            self.assertTrue(game.apply(action, 0))
        self.assertEqual(game.encode(), '2|60|8|2|2|0|0|0')
        self.assertFalse(game.apply('buy', 0))
        game.hp = 1
        self.assertTrue(game.apply('explore', 0))
        self.assertTrue(game.apply('attack', 0))
        self.assertEqual(game.encode(), '0|60|10|2|2|0|0|0')


if __name__ == '__main__':
    unittest.main()
