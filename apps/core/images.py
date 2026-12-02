"""업로드 이미지 손질 — 용량·형식 검사, HEIC 변환, EXIF 회전 보정.

좌표·댓글·자랑 세 군데가 같은 규칙을 써야 한다. 전에는 댓글만
content_type 으로 거르고 좌표는 아무 검사도 안 했다.

**content_type 은 못 믿는다.** 아이폰이 보내는 HEIC 는 브라우저에 따라
image/heic 이기도 하고 application/octet-stream 이기도 하다. 그래서
PIL 로 실제로 열어본다. 못 열면 이미지가 아니다.
"""
import io
import logging
import os
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.utils.translation import gettext as _
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)

MAX_BYTES = getattr(settings, 'MAX_UPLOAD_SIZE', 5 * 1024 * 1024)

# 그대로 저장해도 되는 형식. 손댈 이유가 없으면 다시 압축하지 않는다.
WEB_FORMATS = {'JPEG', 'PNG', 'WEBP', 'GIF'}

# 브라우저가 제대로 그리는 색 모드. CMYK(인쇄용) 는 여기 없다 —
# 포토샵에서 나온 CMYK JPEG 는 형식은 JPEG 라 통과하는데 색이 뒤집힌다.
WEB_MODES = {'RGB', 'L', 'P', 'RGBA'}

# EXIF Orientation 태그 번호
_ORIENTATION = 0x0112


def _mb(n):
    return round(n / (1024 * 1024))


def _orientation_of(img):
    """세워 찍은 폰 사진은 눕혀 저장되고 회전 정보만 EXIF 에 들어온다."""
    try:
        return img.getexif().get(_ORIENTATION, 1) or 1
    except Exception:
        return 1


def has_transparency(img):
    """실제로 비치는 부분이 있는지. 알파 채널만 달려 있고 꽉 찬 경우가 많다"""
    try:
        if img.mode == 'P' and 'transparency' in img.info:
            return True
        if img.mode in ('RGBA', 'LA'):
            return img.convert('RGBA').getchannel('A').getextrema()[0] < 250
    except Exception:
        return True          # 모르겠으면 투명한 것으로 보고 PNG 를 지킨다
    return False


def archive_original(raw, original_name, subdir, stem):
    """업로드된 원본을 media 바깥에 보관한다.

    media/ 는 nginx 가 통째로 열어두고 있어서 원본을 거기 두면 누구나 받아간다.
    원본에는 촬영 위치(EXIF)가 남아 있을 수 있다.
    변환본과 이름(stem)이 같아서 짝이 저절로 맞는다 - 그래서 변환 기록표가 따로 없다.
    """
    try:
        ext = os.path.splitext(original_name or '')[1].lower() or '.jpg'
        root = Path(settings.IMAGE_ORIGINALS_ROOT) / subdir
        root.mkdir(parents=True, exist_ok=True)
        path = root / f'{stem}{ext}'
        if path.exists():
            return str(path)
        path.write_bytes(raw)
        return str(path)
    except Exception as e:
        # 보관에 실패해도 글은 올라가야 한다
        logger.warning('원본 보관 실패 %s: %s', original_name, e)
        return None


def stash_original(f):
    """원본 바이트를 미리 떠 둔다. prepare_upload 가 파일을 바꿔버린다.

    반환: (바이트, 원래이름). archive_original 에 그대로 넘기면 된다.
    """
    if not f:
        return None, ''
    name = getattr(f, 'name', '') or ''
    try:
        f.seek(0)
        raw = f.read()
        f.seek(0)
        return raw, name
    except Exception as e:
        logger.info('원본 바이트를 못 읽음: %s (%s)', name, e)
        return None, name


def name_as(f, stem):
    """저장될 파일 이름을 stem 으로 바꾼다. 확장자는 그대로 둔다.

    카톡·아이폰이 보내는 이름(KakaoTalk_Photo_2026-02-15-17-34-03_001.png)이
    그대로 쌓이면 나중에 아무것도 찾을 수 없다.
    """
    if not f:
        return f
    ext = os.path.splitext(getattr(f, 'name', '') or '')[1].lower() or '.jpg'
    try:
        f.name = '%s%s' % (stem, ext)
    except Exception:
        pass
    return f


def stem_of(name):
    """저장된 파일 이름에서 확장자와 폴더를 뗀 부분.

    **실제로 저장된 이름**에서 뽑아야 한다. 같은 이름이 이미 있으면 Django 가
    뒤에 무작위 글자를 붙이는데, 미리 정한 이름으로 보관하면 짝이 어긋난다.
    """
    return os.path.splitext(os.path.basename(name or ''))[0]


def make_card_thumb(src, *, max_px=None, quality=None):
    """목록 카드에 쓸 작은 사진을 만든다.

    src 는 파일 경로이거나 열린 파일이다. 돌려주는 것은 ContentFile 이고,
    만들 수 없으면 None 이다 (호출한 쪽은 원본 사진으로 넘어가면 된다).

    워터마크가 찍힌 **뒤에** 만들어야 한다. 먼저 만들면 카드에만 워터마크가
    빠진 사진이 걸린다.
    """
    max_px = max_px or getattr(settings, 'CARD_THUMB_PX', 560)
    quality = quality or getattr(settings, 'CARD_THUMB_QUALITY', 78)
    try:
        img = Image.open(src)
        img.load()
        img = ImageOps.exif_transpose(img) or img

        # 이미 카드만 한 사진은 건드리지 않는다. 다시 압축해봐야 화질만 깎이고
        # 오히려 커질 수도 있다. card_url 이 원본으로 넘어간다.
        if img.width <= max_px:
            return None
        if img.mode not in ('RGB', 'L'):
            # 카드 사진은 늘 JPEG 다. JPEG 는 알파를 못 담는다.
            # 비치는 PNG 는 흰 바탕에 올려야 검게 나오지 않는다.
            if img.mode in ('RGBA', 'LA', 'P'):
                img = img.convert('RGBA')
                bg = Image.new('RGB', img.size, (255, 255, 255))
                bg.paste(img, mask=img.split()[-1])
                img = bg
            else:
                img = img.convert('RGB')
        # 긴 변이 아니라 **가로**를 기준으로 줄인다.
        # 카드는 object-fit:cover 로 잘라 쓰기 때문에 세로로 긴 사진이라도
        # 화면에 깔리는 것은 가로 폭이다. 긴 변을 맞추면 세로로 긴 사진의
        # 가로가 423px 까지 내려가서 카드에서 흐릿해진다 (2026-12-02 확인).
        ratio = max_px / img.width
        img = img.resize((max_px, max(1, round(img.height * ratio))), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, 'JPEG', quality=quality, optimize=True, progressive=True)
        name = os.path.basename(getattr(src, 'name', str(src)))
        return ContentFile(buf.getvalue(), name=os.path.splitext(name)[0] + '.jpg')
    except Exception as e:
        logger.warning('카드 사진 만들기 실패: %s (%s)', src, e)
        return None


def prepare_upload(f, *, max_px=None, quality=None, prefer_jpeg=False):
    """업로드 파일을 검사하고 필요하면 바꿔서 돌려준다.

    반환: (파일, 오류메시지). 둘 중 하나는 항상 None 이다.
    - 용량 초과 / 이미지 아님 -> (None, 메시지)
    - 손댈 것 없음            -> (원본 그대로, None)
    - HEIC·회전·큰 사진       -> (새로 만든 JPEG, None)

    prefer_jpeg=True 면 비치는 부분이 없는 PNG 도 JPEG 로 바꾼다.
    카톡 사진·휴대폰 스크린샷이 PNG 로 올라와서 장당 평균 901KB 였다 (JPEG 는 395KB).
    """
    if not f:
        return None, None

    if getattr(f, 'size', 0) > MAX_BYTES:
        return None, _('사진 용량은 %(mb)sMB를 넘을 수 없습니다.') % {'mb': _mb(MAX_BYTES)}

    try:
        f.seek(0)
        img = Image.open(f)
        img.load()
    except Exception as e:
        logger.info('이미지로 못 엶: %s (%s)', getattr(f, 'name', '?'), e)
        return None, _('이미지 파일이 아니거나 열 수 없는 형식입니다. '
                       '(JPG, PNG, WEBP, HEIC)')

    fmt = (img.format or '').upper()
    rotated = _orientation_of(img) != 1
    too_big = bool(max_px) and (img.width > max_px or img.height > max_px)
    heavy_png = prefer_jpeg and fmt == 'PNG' and not has_transparency(img)

    # 손댈 게 없으면 원본을 그대로 쓴다. 괜히 다시 압축하면 화질만 깎인다.
    # (움직이는 GIF 도 여기로 빠져서 원본 그대로 남는다)
    if (fmt in WEB_FORMATS and img.mode in WEB_MODES
            and not rotated and not too_big and not heavy_png):
        f.seek(0)
        return f, None

    try:
        img = ImageOps.exif_transpose(img) or img      # 눕힌 사진 세우기
        if too_big:
            img.thumbnail((max_px, max_px), Image.LANCZOS)

        keep_png = (fmt == 'PNG' and img.mode in WEB_MODES and not heavy_png)
        if not keep_png and img.mode not in ('RGB', 'L'):
            # JPEG 는 알파를 못 담고, CMYK 는 브라우저가 색을 뒤집는다
            img = img.convert('RGB')

        buf = io.BytesIO()
        if keep_png:
            img.save(buf, 'PNG', optimize=True)
            ext = '.png'
        else:
            img.save(buf, 'JPEG',
                     quality=quality or getattr(settings, 'IMAGE_QUALITY', 82),
                     optimize=True, progressive=True)
            ext = '.jpg'

        base = os.path.splitext(os.path.basename(getattr(f, 'name', 'photo')))[0]
        return ContentFile(buf.getvalue(), name=(base or 'photo') + ext), None
    except Exception as e:
        logger.warning('이미지 변환 실패: %s (%s)', getattr(f, 'name', '?'), e)
        return None, _('사진을 처리하지 못했습니다. 다른 사진으로 올려주세요.')
