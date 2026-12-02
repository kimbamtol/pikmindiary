"""목록 카드용 작은 사진과 그 주변.

여기서 막으려는 사고는 세 가지다.

1. **N+1 재발.** 카드 하나가 coord.author 와 coord.images 를 둘 다 건드린다.
   뷰에서 미리 가져오지 않거나, 템플릿이 `images.first` 를 쓰면(프리페치를
   무시하고 다시 묻는다) 한 쪽에 쿼리가 50개씩 늘어난다. 2026-12-02 에
   실제로 64개 중 48개가 그것이었다. 화면은 멀쩡해서 눈으로는 안 보인다.

2. **작은 사진 실패가 글을 깨는 것.** 작은 사진은 원본이 이미 저장된 뒤에
   만든다. 거기서 터지면 글은 올라갔는데 사용자는 500 을 본다.

3. **카드가 빈칸이 되는 것.** 예전 사진에는 작은 사진이 없다. card_url 이
   반드시 원본으로 되돌아가야 한다.
"""
import os
from unittest import mock

from django.conf import settings
from django.test import override_settings
from PIL import Image

from apps.coordinates.models import CoordinateImage
from tests.base import BaseTest, make_image


class 작은사진만들기(BaseTest):
    def test_올리면_만들어진다(self):
        c = self.make_coord()
        ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(1200, 800)))
        ci.refresh_from_db()
        self.assertTrue(ci.thumbnail, '작은 사진이 안 만들어졌다')

    def test_가로가_정해진_값이다(self):
        c = self.make_coord()
        ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(1200, 800)))
        ci.refresh_from_db()
        w = Image.open(os.path.join(settings.MEDIA_ROOT, ci.thumbnail.name)).width
        self.assertEqual(w, settings.CARD_THUMB_PX)

    def test_세로로_긴_사진도_가로를_맞춘다(self):
        # 긴 변을 맞추면 세로로 긴 사진의 가로가 423px 까지 내려가서 흐려진다.
        # 카드는 object-fit:cover 라 화면에 깔리는 것은 가로 폭이다.
        c = self.make_coord()
        ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(800, 1600)))
        ci.refresh_from_db()
        im = Image.open(os.path.join(settings.MEDIA_ROOT, ci.thumbnail.name))
        self.assertEqual(im.width, settings.CARD_THUMB_PX)
        self.assertGreater(im.height, im.width)

    def test_원본이_이미_작으면_안_만든다(self):
        # 다시 압축해봐야 화질만 깎이고 커질 수도 있다.
        c = self.make_coord()
        ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(300, 200)))
        ci.refresh_from_db()
        self.assertFalse(ci.thumbnail)

    def test_원본은_그대로_둔다(self):
        c = self.make_coord()
        ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(1200, 800)))
        ci.refresh_from_db()
        w = Image.open(os.path.join(settings.MEDIA_ROOT, ci.image.name)).width
        self.assertEqual(w, 1200, '원본이 줄어들었다')


class 실패해도글은산다(BaseTest):
    def test_작은사진이_터져도_저장된다(self):
        c = self.make_coord()
        with mock.patch('apps.core.images.make_card_thumb', side_effect=RuntimeError('디스크 꽉 참')):
            ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(1200, 800)))
        ci.refresh_from_db()
        self.assertTrue(ci.pk, '사진 자체가 저장되지 않았다')
        self.assertFalse(ci.thumbnail)

    def test_그래도_카드에_걸_주소가_있다(self):
        c = self.make_coord()
        with mock.patch('apps.core.images.make_card_thumb', return_value=None):
            ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(1200, 800)))
        self.assertIn(ci.image.name, ci.card_url)


class 실패하면_흔적을_안_남긴다(BaseTest):
    """파일을 쓴 뒤 DB 저장이 터지는 구간을 막는다.

    build_thumbnail 은 파일을 먼저 디스크에 쓰고 그다음 DB 에 적는다.
    사이 구간에서 터지면(2026-12-02 의 database is locked 374건) 아무도
    가리키지 않는 파일이 남는다. 재시도는 이름이 겹쳐서 뒤에 임의 문자를
    붙여 새로 만들기 때문에, 먼저 쓴 파일은 영원히 안 쓰인다.
    실제로 374장 18.4MB 가 그렇게 쌓였다.
    """

    def _thumbs(self):
        d = os.path.join(settings.MEDIA_ROOT, 'coordinates', 'thumbs')
        return set(os.listdir(d)) if os.path.isdir(d) else set()

    def test_DB저장이_터지면_쓴_파일을_지운다(self):
        from django.db import models as djm
        from django.db.utils import OperationalError

        c = self.make_coord()
        ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(1200, 800)))
        ci.refresh_from_db()

        # 한 번 지워서 '아직 작은 사진이 없는' 상태로 되돌린다
        os.remove(os.path.join(settings.MEDIA_ROOT, ci.thumbnail.name))
        CoordinateImage.objects.filter(pk=ci.pk).update(thumbnail='')
        ci.refresh_from_db()
        before = self._thumbs()

        with mock.patch.object(djm.Model, 'save',
                               side_effect=OperationalError('database is locked')):
            ok = ci.build_thumbnail()

        self.assertFalse(ok, '실패인데 성공이라고 했다')
        self.assertEqual(
            self._thumbs(), before,
            '파일은 썼는데 DB 저장이 터졌다. 쓴 파일을 지워야 고아가 안 남는다.'
        )
        self.assertFalse(
            ci.thumbnail,
            'DB 에 안 적혔는데 thumbnail 칸이 채워져 있으면, 다음에 다시 '
            '만들지도 않고 없는 파일을 가리켜 카드가 깨진다.'
        )

    def test_칸이_채워져_있고_파일이_없으면_카드가_안_깨진다(self):
        """실제로 글 #35 #36 #37 이 이 상태였다. 원본으로 되돌아가야 한다."""
        c = self.make_coord()
        ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(1200, 800)))
        ci.refresh_from_db()
        os.remove(os.path.join(settings.MEDIA_ROOT, ci.thumbnail.name))

        url = ci.card_url
        self.assertTrue(url, '카드에 걸 주소가 없다')
        self.assertTrue(
            os.path.exists(os.path.join(settings.MEDIA_ROOT, url.split('/media/')[-1])),
            f'card_url 이 없는 파일을 가리킨다: {url}'
        )


class card_url(BaseTest):
    def test_작은_사진이_있으면_그걸_준다(self):
        c = self.make_coord()
        ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(1200, 800)))
        ci.refresh_from_db()
        self.assertIn('thumbs/', ci.card_url)

    def test_없으면_원본으로_되돌아간다(self):
        c = self.make_coord()
        ci = CoordinateImage.objects.create(coordinate=c, image=make_image(size=(300, 200)))
        ci.refresh_from_db()
        self.assertFalse(ci.thumbnail)
        self.assertIn(ci.image.name, ci.card_url)


class 목록쿼리(BaseTest):
    """글이 늘어도 쿼리 수가 늘면 안 된다."""

    def _쿼리수(self, n):
        from django.test.utils import CaptureQueriesContext
        from django.db import connection
        Coordinate = self.make_coord().__class__
        Coordinate.objects.all().delete()
        for i in range(n):
            co = self.make_coord(title=f'글{i}')
            CoordinateImage.objects.create(coordinate=co, image=make_image(size=(700, 500)))
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get('/coordinates/')
        self.assertEqual(r.status_code, 200)
        return len(ctx.captured_queries)

    def test_글이_늘어도_쿼리가_안_늘어난다(self):
        self._쿼리수(3)          # 버리는 한 판. 콘텐츠타입·사이트공지 등이
                                 # 프로세스 캐시에 올라와서 첫 판만 몇 개 더 나간다.
        적게 = self._쿼리수(3)
        많이 = self._쿼리수(25)
        self.assertEqual(
            적게, 많이,
            f'글 3개일 때 {적게}개, 25개일 때 {많이}개. '
            '뷰의 select_related/prefetch_related 가 빠졌거나 '
            '템플릿이 images.first 를 쓰고 있다.')


def _템플릿_설정만(path):
    """{% comment %} 블록을 걷어낸 본문.

    설명 주석에 '이렇게 쓰면 안 된다' 는 예시를 적어두면, 통째로 읽을 때
    그 예시가 실제 코드인 줄 알고 잡힌다.
    """
    import re
    with open(path, encoding='utf-8') as fp:
        body = fp.read()
    return re.sub(r'\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}', '', body, flags=re.S)


class 템플릿규칙(BaseTest):
    """프리페치를 무력화하는 표현을 막는다."""

    카드들 = [
        'templates/coordinates/_card_list.html',
        'templates/accounts/my_bookmarks.html',
        'templates/accounts/user_profile.html',
    ]

    def test_images_first_를_쓰지_않는다(self):
        # images.first 는 prefetch 해둔 것을 무시하고 쿼리를 새로 쏜다.
        # images.all|first 는 프리페치한 목록에서 꺼내 쓴다.
        for path in self.카드들:
            with self.subTest(path):
                self.assertNotIn('images.first', _템플릿_설정만(path))

    def test_card_url_을_쓴다(self):
        for path in self.카드들:
            with self.subTest(path):
                body = _템플릿_설정만(path)
                self.assertIn('im.card_url', body)
                # 카드 사진에 원본을 직접 걸면 안 된다. 다른 사진(프로필·일지)은 상관없다.
                self.assertNotIn('im.image.url', body)

    def test_사진마다_lazy_가_붙어_있다(self):
        # 한 쪽에 카드가 24~30장이다. lazy 가 없으면 전부 한꺼번에 받는다.
        for path in self.카드들:
            with self.subTest(path):
                self.assertIn('loading="lazy"', _템플릿_설정만(path))
