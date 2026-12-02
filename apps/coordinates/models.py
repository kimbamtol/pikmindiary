from django.db import models
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django.core.validators import MinValueValidator, MaxValueValidator


class Coordinate(models.Model):
    """좌표 게시글"""
    
    class Category(models.TextChoices):
        MUSHROOM = 'MUSHROOM', _('버섯')
        BIGFLOWER = 'BIGFLOWER', _('빅플라워')
        SEEDLING = 'SEEDLING', _('모종')
        OTHER = 'OTHER', _('기타')
    
    class Status(models.TextChoices):
        PENDING = 'PENDING', _('대기')
        APPROVED = 'APPROVED', _('승인')
        REJECTED = 'REJECTED', _('거절')
    
    class Region(models.TextChoices):
        KOREA = 'KOREA', _('한국 🇰🇷')
        JAPAN = 'JAPAN', _('일본 🇯🇵')
        NORTH_AMERICA = 'NORTH_AMERICA', _('북미 🌎')
        EUROPE = 'EUROPE', _('유럽 🇪🇺')
        ASIA_OTHER = 'ASIA_OTHER', _('아시아 🌏')
        OTHER = 'OTHER', _('기타 🌍')
    
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='coordinates',
        verbose_name=_('작성자')
    )
    
    title = models.CharField(_('제목'), max_length=100)
    postcard_name = models.CharField(_('엽서이름'), max_length=100, blank=True)
    description = models.TextField(_('설명'), blank=True)
    
    # 위치 정보
    latitude = models.DecimalField(
        _('위도'),
        max_digits=9,
        decimal_places=6,
        validators=[MinValueValidator(-90), MaxValueValidator(90)]
    )
    longitude = models.DecimalField(
        _('경도'),
        max_digits=10,
        decimal_places=6,
        validators=[MinValueValidator(-180), MaxValueValidator(180)]
    )
    
    # 분류
    category = models.CharField(
        _('카테고리'),
        max_length=20,
        choices=Category.choices,
        default=Category.OTHER
    )
    status = models.CharField(
        _('상태'),
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING
    )
    region = models.CharField(
        _('지역'),
        max_length=20,
        choices=Region.choices,
        default=Region.OTHER,
        blank=True
    )
    
    # 집계 필드 (성능 최적화용 - 별도 쿼리 없이 정렬/필터 가능)
    like_count = models.PositiveIntegerField(_('좋아요 수'), default=0)
    view_count = models.PositiveIntegerField(_('조회수'), default=0)
    bookmark_count = models.PositiveIntegerField(_('북마크 수'), default=0)
    comment_count = models.PositiveIntegerField(_('댓글 수'), default=0)
    copy_count = models.PositiveIntegerField(_('복사 수'), default=0)

    # 엽서 변경(너프) 제보
    nerf_report_count = models.PositiveIntegerField(_('엽서 변경 제보 수'), default=0)
    is_nerfed = models.BooleanField(_('엽서 변경됨'), default=False)
    # 그 자리의 버섯·빅플라워가 아예 사라졌다고 운영자가 확정한 상태.
    # is_nerfed(사진이 조금 달라짐)와는 다른 이야기다 - 이건 "가봐야 없다" 는 뜻이다.
    # 확정해도 글은 지우지 않는다. 목록에 흐리게 남겨둬야
    # "어 살아났는데요" 하는 제보를 다시 받을 수 있다.
    is_gone = models.BooleanField(_('없어짐'), default=False)
    gone_at = models.DateTimeField(_('없어짐 확정일'), null=True, blank=True)
    nerfed_at = models.DateTimeField(_('변경 표시일'), null=True, blank=True)
    # 운영자가 제보 목록에서 '확인 완료'를 누른 시각.
    # 이 시각 이후에 들어온 제보만 관리자 화면에 다시 뜬다.
    change_checked_at = models.DateTimeField(_('제보 확인일'), null=True, blank=True)
    
    # 타임스탬프
    created_at = models.DateTimeField(_('작성일'), auto_now_add=True)
    updated_at = models.DateTimeField(_('수정일'), auto_now=True)
    approved_at = models.DateTimeField(_('승인일'), null=True, blank=True)
    # 비회원 작성용 비밀번호
    guest_password = models.CharField(
        _('비회원 비밀번호'),
        max_length=128,
        blank=True,
        help_text=_('비회원이 글 수정/삭제 시 사용')
    )

    # 워터마크 옵션
    watermark_enabled = models.BooleanField(
        _('워터마크 표시'),
        default=False,
        help_text=_('사진에 닉네임 워터마크 표시')
    )
    watermark_name = models.CharField(
        _('워터마크 닉네임'),
        max_length=50,
        blank=True,
        help_text=_('워터마크에 표시될 이름 (비어있으면 작성자 닉네임 사용)')
    )
    
    class Meta:
        verbose_name = _('좌표')
        verbose_name_plural = _('좌표들')
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', '-created_at']),
            models.Index(fields=['category', 'status']),
            models.Index(fields=['-like_count']),
            models.Index(fields=['author', 'status']),
            # 글 올릴 때 '근처에 이미 올라온 글' 을 네모 범위로 찾는다.
            # 이게 없으면 전체를 훑는다.
            models.Index(fields=['status', 'latitude', 'longitude']),
        ]
    
    def __str__(self):
        return f"[{self.get_category_display()}] {self.title}"
    
    def get_coords_string(self):
        """좌표 문자열 반환 (복사용)"""
        return f"{self.latitude}, {self.longitude}"
    
    def detect_region(self):
        """위도/경도로 지역 자동 감지.

        좌표가 비었거나 숫자가 아니면 '기타'로 둔다. 여기서 터지면
        글 등록 자체가 500 이 된다 — 실제로 16번 그랬다.
        """
        try:
            lat = float(self.latitude)
            lon = float(self.longitude)
        except (TypeError, ValueError, ArithmeticError):
            return self.Region.OTHER
        
        # 한국: 위도 33~38.5, 경도 124~130
        if 33 <= lat <= 38.5 and 124 <= lon <= 130:
            return self.Region.KOREA
        
        # 일본: 위도 24~46, 경도 123~154 (한국 제외)
        if 24 <= lat <= 46 and 123 <= lon <= 154:
            return self.Region.JAPAN
        
        # 북미: 위도 15~72, 경도 -170~-50
        if 15 <= lat <= 72 and -170 <= lon <= -50:
            return self.Region.NORTH_AMERICA
        
        # 유럽: 위도 35~72, 경도 -25~60
        if 35 <= lat <= 72 and -25 <= lon <= 60:
            return self.Region.EUROPE
        
        # 아시아 기타: 위도 -10~55, 경도 60~150 (한국/일본 제외)
        if -10 <= lat <= 55 and 60 <= lon <= 150:
            return self.Region.ASIA_OTHER
        
        return self.Region.OTHER
    
    def save(self, *args, **kwargs):
        """저장 시 지역 자동 감지"""
        if not self.region or self.region == self.Region.OTHER:
            self.region = self.detect_region()
        super().save(*args, **kwargs)


class CoordinateImage(models.Model):
    """좌표 게시글 이미지"""

    coordinate = models.ForeignKey(
        Coordinate,
        on_delete=models.CASCADE,
        related_name='images',
        verbose_name=_('좌표')
    )
    image = models.ImageField(
        _('이미지'),
        upload_to='coordinates/'
    )
    # 목록 카드에 쓰는 작은 사진. 비어 있으면 원본을 그대로 쓴다(card_url 참고).
    # 카드 칸은 아무리 커도 271px 인데 원본은 1023px 이라, 목록 한 쪽에서
    # 쓸데없이 2MB 넘게 받아가고 있었다. 설정은 settings.CARD_THUMB_PX.
    thumbnail = models.ImageField(
        _('카드용 작은 사진'),
        upload_to='coordinates/thumbs/',
        blank=True, null=True
    )
    order = models.PositiveSmallIntegerField(_('순서'), default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _('좌표 이미지')
        verbose_name_plural = _('좌표 이미지들')
        ordering = ['order', 'created_at']

    def __str__(self):
        return f"{self.coordinate.title} - 이미지 {self.order + 1}"

    @property
    def card_url(self):
        """목록 카드에 걸 주소. 작은 사진이 없으면 원본으로 넘어간다.

        예전에 올라온 사진에는 작은 사진이 없을 수 있고, 만들다 실패할 수도
        있다. 그때 카드가 빈칸이 되면 안 되므로 반드시 원본으로 되돌아간다.

        **칸이 채워져 있어도 파일이 있는지 확인한다.** 2026-12-02 에 글
        #35 #36 #37 이 「칸은 채워졌는데 파일은 없는」 상태였고 카드가 깨져
        보였다. 쓰는 쪽(build_thumbnail)도 고쳤지만, 파일이 지워지거나 일부만
        복원되는 일은 바깥에서도 생긴다. 깨진 카드는 회원 눈에 바로 보인다.

        비용은 카드 30장에 60µs 다(로컬 디스크 stat 30번). 렌더가 수십 ms
        이므로 무시할 수 있다. 저장소를 원격으로 바꾸면 이 줄은 네트워크
        호출이 되므로 그때 다시 생각해야 한다.
        """
        if self.thumbnail:
            try:
                if self.thumbnail.storage.exists(self.thumbnail.name):
                    return self.thumbnail.url
            except (ValueError, OSError):
                pass
        return self.image.url if self.image else ''

    def save(self, *args, **kwargs):
        """저장 시 워터마크 적용, 그 뒤에 카드용 작은 사진"""
        super().save(*args, **kwargs)

        # 워터마크 적용
        if self.coordinate.watermark_enabled and self.image:
            self._apply_watermark()

        # 작은 사진은 반드시 워터마크 **뒤에** 만든다.
        # 먼저 만들면 카드에만 워터마크 없는 사진이 걸린다.
        if self.image and not self.thumbnail:
            self.build_thumbnail()

    def build_thumbnail(self):
        """카드용 작은 사진을 만들어 붙인다. 실패해도 글은 그대로 둔다.

        여기서 터지면 사진은 이미 저장된 뒤라 사용자는 500 화면을 보는데
        글은 올라가 있는 상태가 된다. 그래서 전부 삼킨다.
        """
        from apps.core.images import make_card_thumb
        written = None
        try:
            thumb = make_card_thumb(self.image.path)
            if thumb:
                # 이 줄에서 파일이 디스크에 먼저 쓰이고, 그다음 줄에서 DB 에 적힌다.
                self.thumbnail.save(thumb.name, thumb, save=False)
                written = self.thumbnail.name
                super().save(update_fields=['thumbnail'])
                return True
        except Exception as e:
            # 파일은 썼는데 DB 저장이 터진 경우를 되돌린다. 안 되돌리면 아무도
            # 가리키지 않는 파일이 남고, 재시도가 이름 뒤에 임의 문자를 붙여
            # 새로 만들기 때문에 그 파일은 영원히 안 쓰인다. 2026-12-02 에
            # 「database is locked」로 이렇게 374장(18.4MB)이 쌓였다.
            if written:
                try:
                    self.thumbnail.storage.delete(written)
                except Exception:
                    pass
                self.thumbnail = ''
            import logging
            logging.getLogger(__name__).warning(
                '카드용 작은 사진 실패 (원본은 그대로 씀) pk=%s: %s', self.pk, e)
        return False

    def _apply_watermark(self):
        """이미지에 워터마크 적용"""
        from PIL import Image, ImageDraw, ImageFont
        import os

        try:
            img_path = self.image.path
            img = Image.open(img_path)

            # RGBA로 변환 (투명도 지원)
            if img.mode != 'RGBA':
                img = img.convert('RGBA')

            # 워터마크 텍스트 결정
            watermark_text = self.coordinate.watermark_name
            if not watermark_text:
                if self.coordinate.author:
                    watermark_text = self.coordinate.author.nickname
                else:
                    watermark_text = "피크민다이어리"

            # 워터마크 레이어 생성
            txt_layer = Image.new('RGBA', img.size, (255, 255, 255, 0))
            draw = ImageDraw.Draw(txt_layer)

            # 폰트 크기 계산 (이미지 너비의 5% - 더 굵직하게)
            font_size = max(24, int(img.width * 0.05))

            # 시스템 폰트 사용 (한글 지원 - Bold 폰트 우선)
            try:
                # 우분투/데비안 한글 Bold 폰트
                font = ImageFont.truetype('/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf', font_size)
            except OSError:
                try:
                    # 일반 나눔고딕
                    font = ImageFont.truetype('/usr/share/fonts/truetype/nanum/NanumGothic.ttf', font_size)
                except OSError:
                    try:
                        # 대체 폰트
                        font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', font_size)
                    except OSError:
                        font = ImageFont.load_default()

            # 텍스트 크기 계산
            bbox = draw.textbbox((0, 0), watermark_text, font=font)
            text_width = bbox[2] - bbox[0]
            text_height = bbox[3] - bbox[1]

            # 워터마크 위치 계산 (중앙 영역 대각선 배치)
            # 이미지 중앙에서 좌상단, 우하단으로 대각선 배치
            center_x = img.width // 2
            center_y = img.height // 2
            offset = int(min(img.width, img.height) * 0.15)  # 중앙에서 15% 떨어진 위치

            positions = [
                # 중앙-좌상단
                (center_x - offset - text_width // 2, center_y - offset - text_height // 2),
                # 중앙-우하단
                (center_x + offset - text_width // 2, center_y + offset - text_height // 2),
            ]

            # 더 연한 반투명 텍스트 (투명도 낮춤)
            outline_color = (0, 0, 0, 40)  # 테두리 더 연하게
            text_color = (255, 255, 255, 80)  # 텍스트 더 연하게

            for x, y in positions:
                # 테두리 (연한 검은색)
                for dx, dy in [(-2, -2), (-2, 2), (2, -2), (2, 2), (-2, 0), (2, 0), (0, -2), (0, 2)]:
                    draw.text((x + dx, y + dy), watermark_text, font=font, fill=outline_color)
                # 메인 텍스트 (연한 반투명 흰색)
                draw.text((x, y), watermark_text, font=font, fill=text_color)

            # 레이어 합성
            watermarked = Image.alpha_composite(img, txt_layer)

            # RGB로 변환 후 저장 (JPEG 호환)
            watermarked = watermarked.convert('RGB')
            from django.conf import settings as dj_settings
            watermarked.save(
                img_path,
                quality=getattr(dj_settings, 'IMAGE_QUALITY', 82),
                optimize=True, progressive=True,
            )

        except Exception as e:
            # 워터마크 실패해도 이미지는 유지
            import logging
            logging.error(f"워터마크 적용 실패: {e}")


class NerfReport(models.Model):
    """엽서가 바뀌었다는 제보 - 비회원 포함 1인 1표

    무엇이 달라졌는지(`change_kind`)까지 같이 받는다. 제보자는 현장에서 보고
    누르는 사람이라 이미 답을 알고 있고, 그 한 줄이 있으면 운영자가 글마다
    게임을 켜보지 않아도 된다. 2026-11 기준 댓글로만 들어오던 정보다.
    """

    class ChangeKind(models.TextChoices):
        PHOTO = 'PHOTO', _('사진이 달라요')
        MUSHROOM = 'MUSHROOM', _('버섯이 됐어요')
        BIGFLOWER = 'BIGFLOWER', _('빅플라워가 됐어요')
        SEEDLING = 'SEEDLING', _('모종이 됐어요')
        GONE = 'GONE', _('아예 없어졌어요')
        ALIVE = 'ALIVE', _('아직 있어요')

    # 「아직 있어요」는 반대표다. 제보 수에 섞으면 안 된다.
    # 이게 [너프됨] 자동 계산에 들어가면, 멀쩡하다고 말한 사람이
    # 오히려 너프 표시를 켜는 꼴이 된다.
    COUNTED_KINDS = (
        ChangeKind.PHOTO, ChangeKind.MUSHROOM, ChangeKind.BIGFLOWER,
        ChangeKind.SEEDLING, ChangeKind.GONE,
    )

    # 분류 정정으로 이어지는 제보만 매핑한다 (PHOTO/GONE/ALIVE 는 분류를 바꾸지 않는다)
    CATEGORY_FOR_KIND = {
        ChangeKind.MUSHROOM: Coordinate.Category.MUSHROOM,
        ChangeKind.BIGFLOWER: Coordinate.Category.BIGFLOWER,
        ChangeKind.SEEDLING: Coordinate.Category.SEEDLING,
    }

    coordinate = models.ForeignKey(
        Coordinate,
        on_delete=models.CASCADE,
        related_name='nerf_reports',
        verbose_name=_('좌표')
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True, blank=True,
        related_name='nerf_reports',
        verbose_name=_('회원')
    )
    change_kind = models.CharField(
        _('무엇이 달라졌나'),
        max_length=16,
        choices=ChangeKind.choices,
        default=ChangeKind.PHOTO,
    )
    session_key = models.CharField(_('세션 키'), max_length=40, blank=True, db_index=True)
    ip_address = models.GenericIPAddressField(_('IP'), null=True, blank=True)
    created_at = models.DateTimeField(_('제보일'), auto_now_add=True)

    class Meta:
        verbose_name = _('엽서 변경 제보')
        verbose_name_plural = _('엽서 변경 제보')
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['coordinate', 'user'],
                condition=models.Q(user__isnull=False),
                name='unique_nerf_report_user'
            ),
            models.UniqueConstraint(
                fields=['coordinate', 'session_key'],
                condition=models.Q(user__isnull=True),
                name='unique_nerf_report_session'
            ),
        ]

    def __str__(self):
        who = self.user.nickname if self.user else f'비회원({self.session_key[:6]})'
        return f'{who} -> {self.coordinate.title} ({self.get_change_kind_display()})'

    @property
    def suggested_category(self):
        """이 제보가 가리키는 분류. 분류와 무관한 제보면 None"""
        return self.CATEGORY_FOR_KIND.get(self.change_kind)
