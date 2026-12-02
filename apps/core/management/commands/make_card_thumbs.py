"""쌓여 있는 좌표 사진에 카드용 작은 사진을 만들어 붙인다.

목록 카드는 아무리 커도 271px 인데 원본은 1023px 이다. 그대로 내보내면
한 쪽(카드 24~30장)에서 2MB 넘게 헛되이 받아간다.

    python manage.py make_card_thumbs            # 없는 것만
    python manage.py make_card_thumbs --all      # 있는 것도 다시
    python manage.py make_card_thumbs --limit 50 # 맛만 보기

원본 사진은 건드리지 않는다. 작은 사진만 따로 만들어 붙인다.
중간에 끊겨도 다시 돌리면 이어서 한다.
"""
import os
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q

from apps.coordinates.models import CoordinateImage


class Command(BaseCommand):
    help = '좌표 사진에 카드용 작은 사진을 만든다'

    def add_arguments(self, parser):
        parser.add_argument('--all', action='store_true',
                            help='이미 있는 것도 다시 만든다')
        parser.add_argument('--limit', type=int, default=0,
                            help='이만큼만 하고 멈춘다 (0이면 전부)')

    def handle(self, *args, **opts):
        qs = CoordinateImage.objects.exclude(image='').order_by('pk')
        if not opts['all']:
            qs = qs.filter(Q(thumbnail='') | Q(thumbnail__isnull=True))
        if opts['limit']:
            qs = qs[:opts['limit']]

        total = qs.count()
        self.stdout.write(f'대상 {total}장')
        if not total:
            return

        done = skipped = failed = already_small = 0
        before = after = 0
        started = time.time()

        for i, ci in enumerate(qs.iterator(chunk_size=100), 1):
            src = os.path.join(settings.MEDIA_ROOT, ci.image.name)
            if not os.path.exists(src):
                skipped += 1
                continue
            src_size = os.path.getsize(src)

            # 원본이 이미 카드만 하면 만들 필요가 없다. 실패가 아니다.
            try:
                from PIL import Image
                if Image.open(src).width <= settings.CARD_THUMB_PX:
                    already_small += 1
                    continue
            except Exception:
                pass

            if opts['all'] and ci.thumbnail:
                ci.thumbnail.delete(save=False)
                ci.thumbnail = None

            if ci.build_thumbnail():
                done += 1
                before += src_size
                try:
                    after += ci.thumbnail.size
                except Exception:
                    pass
            else:
                failed += 1

            if i % 200 == 0:
                self.stdout.write(f'  {i}/{total} ...')

        secs = time.time() - started
        self.stdout.write('')
        self.stdout.write(f'만듦 {done} / 원본이 이미 작음 {already_small} / '
                          f'원본없음 {skipped} / 실패 {failed}')
        if done and before:
            self.stdout.write(
                f'원본 {before/1024/1024:.1f}MB -> 작은 사진 {after/1024/1024:.1f}MB '
                f'({after/before*100:.0f}%)')
            self.stdout.write(f'장당 평균 {before//done//1024}KB -> {after//done//1024}KB')
        self.stdout.write(f'{secs:.0f}초 걸림')
