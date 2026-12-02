"""방문자 IP 를 알아내는 길과, 봇 차단 규칙을 지킨다.

여기서 막으려는 사고는 두 가지다.

1. IP 차단이 조용히 무력화되는 것.
   Django 코드는 X-Forwarded-For 의 맨 앞 값을 방문자 IP 로 쓴다. 그 값이
   믿을 만한 이유는 오직 nginx 가 헤더를 통째로 덮어쓰기 때문이다. nginx
   기본값($proxy_add_x_forwarded_for)으로 되돌아가면 방문자가 맨 앞 값을
   직접 정할 수 있게 되고, 차단당한 사람이 헤더 한 줄로 빠져나간다.
   2026-12-02 에 실제로 재현해서 확인했다. 화면에는 아무 표시도 나지 않는다.

2. 진짜 방문자를 봇으로 오해해서 막는 것.
   차단 규칙은 정규식이라 조금만 넓어도 멀쩡한 사람이 403 을 본다.
   그 사람은 왜 막혔는지 알 길이 없고 우리도 모른다.
   그래서 실제로 쓰이는 UA 들이 규칙에 안 걸리는지 하나하나 확인한다.
"""
import os
import re
import unittest

from django.http import HttpResponse
from django.test import RequestFactory, TestCase

from apps.accounts.middleware import BanCheckMiddleware

NGINX_PROXY = '/etc/nginx/snippets/pikmin-proxy.conf'
NGINX_REALIP = '/etc/nginx/conf.d/cloudflare-realip.conf'
NGINX_BADBOTS = '/etc/nginx/conf.d/pikmin-badbots.conf'


def _read(path):
    with open(path, encoding='utf-8') as fp:
        return fp.read()


def _rules_only(path):
    """주석을 뺀 실제 설정 줄만 돌려준다.

    주석에 '이렇게 하면 안 된다' 는 예시를 적어두는 일이 많은데,
    통째로 읽으면 그 예시가 설정인 줄 알고 잡힌다.
    """
    out = []
    for line in _read(path).splitlines():
        line = line.split('#', 1)[0].strip()
        if line:
            out.append(line)
    return '\n'.join(out)


class 미들웨어가IP를읽는법(TestCase):
    def setUp(self):
        self.rf = RequestFactory()
        self.mw = BanCheckMiddleware(lambda r: HttpResponse('ok'))

    def test_맨_앞_값을_쓴다(self):
        req = self.rf.get('/')
        req.META['HTTP_X_FORWARDED_FOR'] = '203.0.113.5, 10.0.0.1'
        self.assertEqual(self.mw._get_client_ip(req), '203.0.113.5')

    def test_헤더가_없으면_REMOTE_ADDR(self):
        req = self.rf.get('/')
        req.META.pop('HTTP_X_FORWARDED_FOR', None)
        req.META['REMOTE_ADDR'] = '203.0.113.6'
        self.assertEqual(self.mw._get_client_ip(req), '203.0.113.6')


@unittest.skipUnless(os.path.exists(NGINX_PROXY), 'nginx 설정이 없는 곳에서는 건너뛴다')
class Nginx가헤더를막아준다(TestCase):
    """이게 깨지면 위의 '맨 앞 값을 쓴다' 가 보안 구멍이 된다."""

    def test_X_Forwarded_For_를_덮어쓴다(self):
        conf = _read(NGINX_PROXY)
        self.assertIn('proxy_set_header X-Forwarded-For $remote_addr;', conf)

    def test_덧붙이는_기본값을_쓰지_않는다(self):
        self.assertNotIn('$proxy_add_x_forwarded_for', _rules_only(NGINX_PROXY))

    def test_사이트가_이_파일을_쓴다(self):
        site = '/etc/nginx/sites-available/pikmin-diary'
        if not os.path.exists(site):
            self.skipTest('사이트 설정 없음')
        conf = _rules_only(site)
        self.assertIn('include snippets/pikmin-proxy.conf;', conf)
        self.assertNotIn('include proxy_params;', conf)


@unittest.skipUnless(os.path.exists(NGINX_REALIP), 'nginx 설정이 없는 곳에서는 건너뛴다')
class 진짜IP를되찾는다(TestCase):
    def test_CF_Connecting_IP_를_쓴다(self):
        # X-Forwarded-For 는 위조가 되고 CF-Connecting-IP 는 안 된다.
        # Cloudflare 가 직접 덮어쓰고, 흉내내서 보내면 오류 1000 으로 막는다.
        self.assertIn('real_ip_header CF-Connecting-IP;', _read(NGINX_REALIP))

    def test_Cloudflare_대역에서만_믿는다(self):
        conf = _rules_only(NGINX_REALIP)
        self.assertIn('set_real_ip_from 104.16.0.0/13;', conf)
        self.assertIn('set_real_ip_from 172.64.0.0/13;', conf)
        # 아무 데서나 믿으면 원본 주소를 직접 아는 사람이 위조할 수 있다.
        self.assertNotIn('set_real_ip_from 0.0.0.0/0', conf)


@unittest.skipUnless(os.path.exists(NGINX_BADBOTS), 'nginx 설정이 없는 곳에서는 건너뛴다')
class 봇차단이진짜사람을막지않는다(TestCase):
    """규칙을 넓히기 전에 여기부터 깨진다."""

    # 실제 기록에서 가져온, 반드시 통과해야 하는 UA 들
    진짜 = {
        '윈도우 크롬': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36',
        '안드로이드 삼성인터넷': 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 '
                        '(KHTML, like Gecko) SamsungBrowser/31.0 Chrome/148.0.0.0 '
                        'Mobile Safari/537.36',
        '리눅스 PC 크롬': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                     '(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36',
        '아이폰 사파리': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) '
                    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.6.1 '
                    'Mobile/15E148 Safari/604.1',
        '네이버 인앱': 'Mozilla/5.0 (Linux; Android 17; SM-S928N Build/CP2A.260605.016; wv) '
                   'AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/128.0.0.0 '
                   'Mobile Safari/537.36 NAVER(inapp; search; 2100; 12.18.7)',
        '구글봇': 'Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)',
        '빙봇': 'Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)',
    }

    # 막아야 하는 것들 (2026-12-01 기록에서 실제로 나온 모습 그대로)
    가짜 = {
        '리눅스PC인데 삼성인터넷': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                          '(KHTML, like Gecko) SamsungBrowser/31.0 Chrome/148.0.0.0 '
                          'Safari/537.36',
        '크롬 버전 두 자리': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/131.0 Safari/537.36',
        'UA 잘림': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
    }

    @classmethod
    def 규칙들(cls):
        """map 파일에서 정규식만 뽑아 파이썬 정규식으로 옮긴다."""
        out = []
        for line in _read(NGINX_BADBOTS).splitlines():
            line = line.strip()
            if not line.startswith('"~'):
                continue
            pattern = line.split('"')[1]
            flags = 0
            if pattern.startswith('~*'):
                flags = re.IGNORECASE
                pattern = pattern[2:]
            else:
                pattern = pattern[1:]
            out.append(re.compile(pattern, flags))
        return out

    def test_규칙이_세_개다(self):
        # 조용히 늘어나면 오탐 위험도 같이 는다. 늘릴 때는 이 숫자도 같이 고친다.
        self.assertEqual(len(self.규칙들()), 3)

    def test_진짜_방문자는_하나도_안_걸린다(self):
        규칙 = self.규칙들()
        for 이름, ua in self.진짜.items():
            with self.subTest(이름):
                걸린것 = [r.pattern for r in 규칙 if r.search(ua)]
                self.assertEqual(걸린것, [], f'{이름} 이 막힌다')

    def test_가짜는_전부_걸린다(self):
        규칙 = self.규칙들()
        for 이름, ua in self.가짜.items():
            with self.subTest(이름):
                self.assertTrue(any(r.search(ua) for r in 규칙), f'{이름} 이 안 막힌다')

    # 우리가 직접 돌리는 감시 스크립트. 사이트가 열리는지 5분마다 확인하고
    # 안 열리면 슬랙으로 알린다. Cloudflare 가 로봇 이름에 늦게 응답해서
    # 일부러 브라우저 이름을 쓰는데, 그래서 이 차단 규칙의 사정권에 들어온다.
    감시스크립트 = '/home/tori/hermes/bin/watch_host.py'

    def test_우리_감시_스크립트가_안_막힌다(self):
        """2026-12-02 에 이걸로 6시간 넘게 「사이트가 안 열려요」 가 잘못 나갔다.

        차단한 쪽은 nginx 였고 알림은 「403」만 말해줬다. 사이트는 멀쩡했고
        gunicorn 을 재시작해도 안 고쳐졌다. 규칙을 넓힐 때 제일 먼저 밟는
        돌이 자기 발등이다.
        """
        if not os.path.exists(self.감시스크립트):
            self.skipTest('감시 스크립트가 없는 환경이다')
        m = re.search(r'^UA = "(.*)"', _read(self.감시스크립트), re.M)
        self.assertIsNotNone(m, '감시 스크립트에서 UA 를 못 찾았다')
        ua = m.group(1)
        걸린것 = [r.pattern for r in self.규칙들() if r.search(ua)]
        self.assertEqual(
            걸린것, [],
            f'감시 스크립트가 차단된다. 사이트가 멀쩡한데도 「안 열려요」 '
            f'알림이 계속 나간다.\n  UA: {ua}\n  걸린 규칙: {걸린것}'
        )

    def test_자기를_밝히는_봇은_건드리지_않는다(self):
        # 검색에 글이 걸려야 사람이 들어온다. 11/27 에 사이트맵을 고쳐서
        # 2,100여 개를 다시 색인시키는 중이라 더욱 막으면 안 된다.
        conf = _read(NGINX_BADBOTS)
        for 이름 in ('Googlebot', 'bingbot', 'Yeti', 'Daum'):
            self.assertNotIn(f'"~{이름}', conf)


@unittest.skipUnless(os.path.exists('/etc/nginx/sites-available/pikmin-diary'),
                     'nginx 설정이 없는 곳에서는 건너뛴다')
class 경로차단이안전하다(TestCase):
    SITE = '/etc/nginx/sites-available/pikmin-diary'

    def test_인증서_갱신_통로를_막지_않는다(self):
        # 이걸 막으면 두 달 뒤 HTTPS 가 죽는다. 그때는 이미 늦다.
        conf = _read(self.SITE)
        self.assertIn('location ^~ /.well-known/', conf)
        self.assertIn('(?!well-known)', conf)

    def test_444를_쓰지_않는다(self):
        # 444(응답 없이 연결 끊기)는 Cloudflare 가 원본 장애로 받아들인다.
        # 그러면 워커가 「사이트가 멈춰 있습니다」 를 띄운다.
        self.assertNotIn('return 444', _rules_only(self.SITE))
