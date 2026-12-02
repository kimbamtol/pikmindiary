"""DB 잠김 설정이 제 짝으로 들어 있는지 지킨다.

2026-12-02 에 쌓인 사진 2,900장의 작은 사진을 만들다가 「database is locked」가
374번 났다. 원인은 SQLite 기본 설정 두 가지였다.

  journal_mode=delete   쓰는 동안 읽기가 전부 막힌다
  BEGIN DEFERRED        읽다가 쓰려는 순간 자리를 달라고 하는데, 그 사이 남이
                        먼저 잡으면 기다리지 못하고 즉시 에러가 난다

여기서 제일 중요한 건 **WAL 만 켜면 더 나빠진다**는 것이다. WAL 에서는 읽기가
스냅샷을 잡기 때문에, 그 사이 누가 쓰고 가면 올라갈 방법이 아예 없다.
실제로 재보면 이렇다 (5개가 동시에 300번 읽고 쓰기).

  journal   BEGIN        성공   database is locked
  delete    DEFERRED      291      9
  delete    IMMEDIATE     300      0
  wal       DEFERRED       28    272      ← WAL 만 켠 경우
  wal       IMMEDIATE     300      0      ← 지금 설정

그래서 이 둘은 반드시 같이 간다. 아래 테스트는 문자열만 확인하지 않고
실제로 재현해서 규칙이 참인지 본다.
"""
import os
import sqlite3
import tempfile
import threading

from django.conf import settings
from django.db import connection
from django.test import TestCase


def _init_pragmas():
    """settings 의 init_command 를 {이름: 값} 으로 돌려준다."""
    cmd = settings.DATABASES['default'].get('OPTIONS', {}).get('init_command', '')
    out = {}
    for part in cmd.split(';'):
        part = part.strip()
        if not part.upper().startswith('PRAGMA '):
            continue
        body = part[len('PRAGMA '):]
        if '=' in body:
            k, v = body.split('=', 1)
            out[k.strip().lower()] = v.strip().strip('"\'').lower()
    return out


class DB설정(TestCase):

    def test_WAL과IMMEDIATE는_반드시_같이_간다(self):
        """하나만 있으면 안 된다. WAL 만 있으면 오히려 사고가 커진다."""
        pragmas = _init_pragmas()
        opts = settings.DATABASES['default'].get('OPTIONS', {})

        journal = pragmas.get('journal_mode')
        txmode = (opts.get('transaction_mode') or 'DEFERRED').upper()

        self.assertEqual(
            journal, 'wal',
            'journal_mode=WAL 이 빠졌다. delete 모드는 쓰는 동안 읽기를 막는다.'
        )
        self.assertEqual(
            txmode, 'IMMEDIATE',
            "journal_mode=WAL 인데 transaction_mode 가 IMMEDIATE 가 아니다. "
            "이 조합이 제일 위험하다 - 읽기 스냅샷을 쓰기로 올릴 수 없어서 "
            "「database is locked」가 300번에 272번 난다. 둘은 같이 바꾼다."
        )

    def test_남이_쓰는_중이면_기다린다(self):
        """timeout 이 짧으면 조금만 몰려도 에러가 난다."""
        opts = settings.DATABASES['default'].get('OPTIONS', {})
        self.assertGreaterEqual(
            opts.get('timeout', 5), 20,
            'timeout 이 20초 미만이다. Django 기본 5초는 글이 몰리면 모자란다.'
        )

    def test_커밋은_디스크까지_확실히_쓴다(self):
        """WAL 로 바꾸면서 synchronous 를 낮추는 설정이 흔하다.

        그러면 전원이 갑자기 꺼질 때 마지막 몇 건이 사라진다. 막으려던 건
        느림이 아니라 잠김이었으니 내구성은 그대로 둔다.
        """
        self.assertEqual(
            _init_pragmas().get('synchronous'), 'full',
            'synchronous 가 FULL 이 아니다. 글 한 건은 되돌릴 수 없다.'
        )

    def test_wal파일이_무한정_커지지_않는다(self):
        self.assertIn('wal_autocheckpoint', _init_pragmas(),
                      'wal_autocheckpoint 가 없으면 db.sqlite3-wal 이 계속 자란다.')

    def test_설정이_실제_연결에_붙는다(self):
        """settings 에 적어두기만 하고 연결에 안 붙으면 의미가 없다.

        journal_mode 는 여기서 못 본다. 테스트 DB 는 메모리라 WAL 이
        아예 불가능하고 늘 'memory' 가 나온다. 그래서 OPTIONS 가 전달되는지는
        busy_timeout 으로 확인하고, journal_mode 는 아래에서 운영 파일을
        직접 열어 본다.
        """
        with connection.cursor() as c:
            c.execute('PRAGMA busy_timeout')
            self.assertGreaterEqual(
                c.fetchone()[0], 20000,
                'OPTIONS 의 timeout 이 연결에 반영되지 않았다.'
            )

    def test_운영_DB_파일이_실제로_WAL이다(self):
        """설정만 WAL 이고 파일은 그대로인 경우를 잡는다.

        journal_mode 는 DB 파일 머리에 적히기 때문에, 설정을 넣어도 한 번은
        연결해서 전환해 줘야 한다. 둘이 어긋나면 사람은 WAL 이라고 믿는데
        실제로는 delete 로 돌아간다.
        """
        # DATABASES['NAME'] 은 테스트 중에 테스트 DB 로 바뀌어 있다.
        # 그래서 settings 가 쓰는 것과 같은 경로를 직접 만든다.
        path = str(settings.BASE_DIR / 'db.sqlite3')
        if not os.path.exists(path):
            self.skipTest('운영 DB 파일이 없는 환경이다 (CI 등)')
        c = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            mode = c.execute('PRAGMA journal_mode').fetchone()[0].lower()
        finally:
            c.close()
        self.assertEqual(
            mode, 'wal',
            f'db.sqlite3 이 아직 {mode} 다. 한 번 연결해서 전환해야 한다.'
        )


class 잠김재현(TestCase):
    """규칙이 참인지 실제로 재본다. 운영 DB 는 건드리지 않고 임시 파일을 쓴다."""

    WORKERS = 4
    ROUNDS = 25

    def _부딪혀본다(self, journal, txmode):
        """읽고 나서 쓰는 트랜잭션을 여러 개 동시에 돌려 에러 수를 센다."""
        fd, path = tempfile.mkstemp(suffix='.sqlite3')
        os.close(fd)
        os.remove(path)
        try:
            c = sqlite3.connect(path)
            c.execute(f'PRAGMA journal_mode={journal}')
            c.execute('CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)')
            c.execute("INSERT INTO t (v) VALUES ('seed')")
            c.commit()
            c.close()

            잠김 = {'n': 0}
            성공 = {'n': 0}
            자물쇠 = threading.Lock()

            def 일꾼(n):
                c = sqlite3.connect(path, timeout=5.0, isolation_level=None)
                c.execute('PRAGMA busy_timeout=5000')
                for i in range(self.ROUNDS):
                    try:
                        c.execute(f'BEGIN {txmode}')
                        c.execute('SELECT COUNT(*) FROM t').fetchone()
                        c.execute('INSERT INTO t (v) VALUES (?)', (f'{n}-{i}',))
                        c.execute('COMMIT')
                        with 자물쇠:
                            성공['n'] += 1
                    except sqlite3.OperationalError as e:
                        if 'locked' not in str(e) and 'busy' not in str(e):
                            raise
                        with 자물쇠:
                            잠김['n'] += 1
                        try:
                            c.execute('ROLLBACK')
                        except sqlite3.Error:
                            pass
                c.close()

            일꾼들 = [threading.Thread(target=일꾼, args=(i,))
                      for i in range(self.WORKERS)]
            for t in 일꾼들:
                t.start()
            for t in 일꾼들:
                t.join()
            return 성공['n'], 잠김['n']
        finally:
            for ext in ('', '-wal', '-shm'):
                if os.path.exists(path + ext):
                    os.remove(path + ext)

    def test_지금_설정은_안_터진다(self):
        성공, 잠김 = self._부딪혀본다('wal', 'IMMEDIATE')
        전체 = self.WORKERS * self.ROUNDS
        self.assertEqual(잠김, 0, f'WAL+IMMEDIATE 인데 {잠김}번 잠겼다')
        self.assertEqual(성공, 전체)

    def test_WAL만_켜면_오히려_터진다(self):
        """이게 참이어야 위의 「같이 간다」 규칙이 근거를 갖는다.

        혹시 미래의 SQLite 가 이걸 고쳐서 이 테스트가 깨진다면, 그때는
        settings 의 긴 주석과 이 파일을 같이 고치면 된다. 설정을 되돌리는
        근거는 못 된다 - IMMEDIATE 는 손해가 없다.
        """
        _, 잠김 = self._부딪혀본다('wal', 'DEFERRED')
        self.assertGreater(
            잠김, 0,
            'WAL+DEFERRED 가 안 터졌다. SQLite 동작이 바뀌었는지 확인할 것.'
        )
