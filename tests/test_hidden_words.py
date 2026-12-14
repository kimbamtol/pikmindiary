"""가릴 말 - 회원이 목록과 지도에서 빼두는 말

건의 #24, #31 에서 나왔다. 보기 싫은 소재가 사람마다 다르고, 운영자가 글을
내리는 것만으로는 각자의 기준을 맞출 수 없다.

여기서 지키는 규칙은 네 가지다.

1. 넣어둔 말이 든 글은 목록·검색·지도에서 빠진다. 네 칸(제목·엽서이름·설명·
   닉네임)을 보는데, 이건 검색창이 보는 칸과 똑같다. 검색은 닉네임으로
   찾아지는데 가리기는 안 되면, 닉네임을 넣어둔 사람이 그대로 보게 된다.
2. 몇 개가 빠졌는지 화면에 뜬다. 안 뜨면 글이 사라졌다고 생각하고 신고한다.
3. 일부러 안 거는 자리가 있다. 「가까운 글」은 중복 글을 막는 자리라 가리면
   중복이 늘어난다. 내 북마크는 내가 담은 것이라 보여야 한다.
4. 남의 설정이 내 화면에 영향을 주지 않는다.
"""
from apps.accounts.models import CustomUser
from apps.coordinates.models import Coordinate

from .base import BaseTest


class 가릴말(BaseTest):
    def setUp(self):
        super().setUp()
        self.me = self.make_user(nickname='나')
        self.him = self.make_user(nickname='달리는거북이')
        self.보기싫은글 = self.make_coord(author=self.him, title='남근석')
        self.멀쩡한글 = self.make_coord(author=self.him, title='분수대')
        self.설명에든글 = self.make_coord(
            author=self.me, title='조용한 골목', description='남근 모양 바위가 있다')

    def 가리기(self, *words):
        self.me.hidden_words = ','.join(words)
        self.me.save(update_fields=['hidden_words'])

    # ---------- 거르기 ----------

    def test_넣어둔_말이_든_글은_목록에서_빠진다(self):
        self.가리기('남근')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/')
        self.assertNotContains(r, '남근석')
        self.assertContains(r, '분수대')

    def test_설명에만_들어_있어도_빠진다(self):
        self.가리기('남근')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/')
        self.assertNotContains(r, '조용한 골목')

    def test_닉네임으로도_가릴_수_있다(self):
        """검색창이 닉네임을 보니까 가리기도 봐야 한다"""
        self.가리기('달리는거북이')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/')
        self.assertNotContains(r, '남근석')
        self.assertNotContains(r, '분수대')
        self.assertContains(r, '조용한 골목')

    def test_검색해도_가린_글은_안_나온다(self):
        self.가리기('남근')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/?q=남근석')
        self.assertEqual(r.context['total_count'], 0)

    def test_지도에서도_빠진다(self):
        self.가리기('남근')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/map/')
        self.assertNotContains(r, '남근석')
        self.assertContains(r, '분수대')

    # ---------- 몇 개가 빠졌는지 ----------

    def test_몇_개가_빠졌는지_화면에_뜬다(self):
        self.가리기('남근')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/')
        self.assertEqual(r.context['hidden_count'], 2)
        self.assertContains(r, '2개가 빠져')

    def test_이번엔_다_보기를_누르면_다_나온다(self):
        self.가리기('남근')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/?show_hidden=1')
        self.assertContains(r, '남근석')
        self.assertEqual(r.context['hidden_count'], 0)

    def test_가릴_말이_없으면_세지도_않는다(self):
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/')
        self.assertEqual(r.context['hidden_count'], 0)
        self.assertContains(r, '남근석')

    # ---------- 일부러 안 거는 자리 ----------

    def test_가까운_글에는_안_걸린다(self):
        """중복 글을 막는 자리다. 가리면 안 보이니까 또 올리게 된다"""
        self.가리기('남근')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/nearby/?lat=35.123456&lng=129.123456')
        titles = [row['title'] for row in r.json()['items']]
        self.assertIn('남근석', titles)

    def test_글을_주소로_열면_보인다(self):
        self.가리기('남근')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/%d/' % self.보기싫은글.pk)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '남근석')

    # ---------- 남에게 안 샌다 ----------

    def test_남의_설정은_내_화면에_영향이_없다(self):
        self.가리기('남근')
        other = self.make_user(nickname='딴사람')
        self.client.force_login(other)
        r = self.client.get('/coordinates/')
        self.assertContains(r, '남근석')

    def test_로그인_안_하면_다_보인다(self):
        self.가리기('남근')
        r = self.client.get('/coordinates/')
        self.assertContains(r, '남근석')

    def test_비회원에게는_입력칸이_안_보인다(self):
        r = self.client.get('/coordinates/')
        # 화면에 그린 칸만 센다. base.html 의 스크립트에도 같은 이름이 나온다.
        self.assertNotContains(r, 'id="hideInput"')

    # ---------- 저장 ----------

    def test_저장하면_계정에_남는다(self):
        self.client.force_login(self.me)
        r = self.client.post('/display/hidden/', {'words': '남근, 동상'})
        self.assertEqual(r.status_code, 200)
        self.me.refresh_from_db()
        self.assertEqual(self.me.hidden_word_list(), ['남근', '동상'])

    def test_몇_건에_걸리는지_같이_알려준다(self):
        """0건이면 0건이라고 말해줘야 한다. 걸리는 줄 알고 그냥 보게 되면 안 된다"""
        self.client.force_login(self.me)
        r = self.client.post('/display/hidden/', {'words': '남근,없는말'})
        got = {w['word']: w['count'] for w in r.json()['words']}
        self.assertEqual(got['남근'], 2)
        self.assertEqual(got['없는말'], 0)

    def test_빈_칸과_중복은_버린다(self):
        self.client.force_login(self.me)
        self.client.post('/display/hidden/', {'words': ' 남근 , ,남근,동상'})
        self.me.refresh_from_db()
        self.assertEqual(self.me.hidden_word_list(), ['남근', '동상'])

    def test_너무_많이_넣으면_거절한다(self):
        self.client.force_login(self.me)
        words = ','.join('말%d' % i for i in range(CustomUser.HIDDEN_WORDS_MAX + 1))
        r = self.client.post('/display/hidden/', {'words': words})
        self.assertEqual(r.status_code, 400)
        self.me.refresh_from_db()
        self.assertEqual(self.me.hidden_words, '')

    def test_너무_긴_말은_거절한다(self):
        self.client.force_login(self.me)
        r = self.client.post(
            '/display/hidden/',
            {'words': 'ㄱ' * (CustomUser.HIDDEN_WORD_MAXLEN + 1)})
        self.assertEqual(r.status_code, 400)

    def test_비회원은_저장할_수_없다(self):
        r = self.client.post('/display/hidden/', {'words': '남근'})
        self.assertEqual(r.status_code, 403)

    def test_GET_으로는_안_바뀐다(self):
        self.client.force_login(self.me)
        r = self.client.get('/display/hidden/', {'words': '남근'})
        self.assertEqual(r.status_code, 405)
        self.me.refresh_from_db()
        self.assertEqual(self.me.hidden_words, '')

    # ---------- 쪽 넘기기 ----------

    def test_다_보기는_쪽을_넘겨도_유지된다(self):
        """1쪽과 2쪽의 기준이 다르면 글이 중간에 사라진 것처럼 보인다"""
        self.가리기('남근')
        self.client.force_login(self.me)
        r = self.client.get('/coordinates/?show_hidden=1')
        self.assertIn('show_hidden=1', r.context['qs_prefix'])
        self.assertNotIn('show_hidden', r.context['qs_no_hidden'])


class 가릴말이_속도를_망치지_않는다(BaseTest):
    """가릴 말이 있어도 쿼리 수가 글 수에 따라 늘어나면 안 된다"""

    def setUp(self):
        super().setUp()
        self.me = self.make_user(nickname='나')
        self.me.hidden_words = '남근'
        self.me.save(update_fields=['hidden_words'])

    def 글만들기(self, n):
        for i in range(n):
            self.make_coord(author=self.me, title='좌표%d' % i)

    def 쿼리수(self):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        with CaptureQueriesContext(connection) as ctx:
            self.client.get('/coordinates/map/')
        return len(ctx)

    def test_지도_쿼리_수가_글_수를_안_탄다(self):
        self.client.force_login(self.me)
        self.글만들기(5)
        self.쿼리수()          # 첫 요청은 ContentType 같은 걸 데우느라 더 든다
        적을때 = self.쿼리수()
        self.글만들기(35)
        많을때 = self.쿼리수()
        self.assertEqual(적을때, 많을때)
