"""Coordinates views - 좌표 게시글 CRUD"""
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.contrib.auth.hashers import make_password, check_password

from .models import Coordinate, CoordinateImage
from apps.interactions.models import Like, Bookmark
from apps.rankings.utils import update_user_ranking
from apps.core.images import archive_original, prepare_upload
from django.conf import settings as django_settings
import os
from django.views.decorators.http import require_GET, require_POST

import logging

logger = logging.getLogger(__name__)


def coordinate_list(request):
    """좌표 목록 (검색/필터/정렬) - 무한 스크롤 지원"""
    queryset = Coordinate.objects.filter(status=Coordinate.Status.APPROVED)
    
    # 검색
    query = request.GET.get('q', '')
    if query:
        queryset = queryset.filter(
            Q(title__icontains=query) |
            Q(postcard_name__icontains=query) |
            Q(description__icontains=query) |
            Q(author__nickname__icontains=query)
        )
    
    # 카테고리 필터
    category = request.GET.get('category', '')
    if category:
        queryset = queryset.filter(category=category)
    
    # 지역 필터
    region_filter = request.GET.get('region', '')
    if region_filter:
        queryset = queryset.filter(region=region_filter)

    # 회원이 가려둔 말이 든 글을 뺀다. 「이번만 다 보기」를 누르면 건너뛴다.
    # 몇 개가 빠졌는지 안 보여주면 글이 사라졌다고 생각해서 버그로 신고한다.
    # 그 숫자를 내려면 가리기 전 개수가 필요해서 쿼리가 하나 더 든다.
    # 가릴 말을 등록한 사람에게만 드는 값이다.
    from .hidden import hidden_words_of, exclude_hidden
    from apps.accounts.models import CustomUser
    hidden_words = hidden_words_of(request)
    show_hidden = request.GET.get('show_hidden') == '1'
    hiding = bool(hidden_words) and not show_hidden
    queryset_before_hide = queryset
    if hiding:
        queryset = exclude_hidden(queryset, hidden_words)

    # 정렬
    sort = request.GET.get('sort', 'latest')
    if sort == 'likes':
        queryset = queryset.order_by('-like_count', '-created_at')
    elif sort == 'copies':
        queryset = queryset.order_by('-copy_count', '-created_at')
    elif sort == 'bookmarks':
        queryset = queryset.order_by('-bookmark_count', '-created_at')
    elif sort == 'oldest':
        queryset = queryset.order_by('created_at')
    else:  # latest
        queryset = queryset.order_by('-created_at')
    
    # 한 쪽에 몇 장을 보낼지는 화면 폭이 정한다 (PC 30장 / 그보다 좁으면 24장).
    # 어느 밀도에서도 마지막 줄에 이가 빠지지 않는 수로 골랐다.
    from apps.core.context_processors import page_size as _page_size
    PAGE_SIZE = _page_size(request)

    page_number = request.GET.get('page', '1')
    try:
        page_number = int(page_number)
    except ValueError:
        page_number = 1

    total_count = queryset.count()
    # 가리기 전 개수에서 빼면 몇 개가 빠졌는지 나온다. 가린 사람에게만 묻는다.
    hidden_count = (queryset_before_hide.count() - total_count) if hiding else 0
    total_pages = max(1, -(-total_count // PAGE_SIZE))   # 올림 나누기
    page_number = min(max(page_number, 1), total_pages)  # 없는 쪽을 달라고 해도 끝 쪽을 준다

    offset = (page_number - 1) * PAGE_SIZE
    # 카드 하나가 coord.author 와 coord.images 를 둘 다 건드린다.
    # 이게 없으면 카드마다 쿼리가 두 개씩 더 나간다 (한 쪽에 24~30장이라
    # 쿼리 64개 중 48개가 이것이었다, 2026-12-02 측정).
    # 템플릿에서 images.first 가 아니라 images.all|first 를 써야 prefetch 가 쓰인다.
    first_page_items = list(
        queryset.select_related('author').prefetch_related('images')
        [offset:offset + PAGE_SIZE]
    )
    has_next = total_count > offset + PAGE_SIZE

    # 카드 오른쪽 위 「?」가 쓸 값을 한 번에 붙인다 (쿼리 1개)
    from .gone import attach_gone_state
    attach_gone_state(first_page_items)

    # 쪽번호 줄. 양 끝과 현재 둘레만 보여주고 벌어진 자리는 None(…)으로 남긴다.
    # 2,630장이면 88쪽이라 전부 찍으면 줄이 화면을 넘어간다.
    def _page_window(cur, last, around=2):
        want = {1, last}
        want.update(range(max(1, cur - around), min(last, cur + around) + 1))
        out, prev = [], 0
        for n in sorted(want):
            if prev and n - prev > 1:
                out.append(None)
            out.append(n)
            prev = n
        return out

    # 좁은 화면은 번호가 두 줄로 넘친다. 현재 둘레를 하나만 보여준다.
    page_numbers = _page_window(page_number, total_pages,
                                around=2 if PAGE_SIZE >= 30 else 1)

    # 쪽을 넘겨도 검색어·분류·정렬이 따라가야 한다. 비면 빈 문자열이다.
    from urllib.parse import urlencode
    _keep = {k: v for k, v in (
        ('q', query), ('category', category), ('sort', sort), ('region', region_filter),
        # 다 보기로 켜둔 상태는 쪽을 넘겨도 유지돼야 한다. 안 그러면 2쪽부터
        # 다시 가려져서 1쪽과 2쪽의 기준이 달라진다.
        ('show_hidden', '1' if show_hidden else ''),
    ) if v}
    qs_prefix = (urlencode(_keep) + '&') if _keep else ''
    # 「다 보기」와 「다시 가리기」 링크가 쓸, show_hidden 을 뺀 주소
    _plain = {k: v for k, v in _keep.items() if k != 'show_hidden'}
    qs_no_hidden = (urlencode(_plain) + '&') if _plain else ''

    # 좋아요/북마크 상태 조회
    coord_ids = [c.pk for c in first_page_items]
    user_liked_coords = set()
    user_bookmarked_coords = set()

    if request.user.is_authenticated:
        user_liked_coords = set(
            Like.objects.filter(user=request.user, coordinate_id__in=coord_ids)
            .values_list('coordinate_id', flat=True)
        )
        user_bookmarked_coords = set(
            Bookmark.objects.filter(user=request.user, coordinate_id__in=coord_ids)
            .values_list('coordinate_id', flat=True)
        )
    else:
        liked_list = request.session.get('liked_coords', [])
        user_liked_coords = set(pk for pk in liked_list if pk in coord_ids)

    # AJAX 요청인 경우 JSON으로 카드 HTML 반환
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        from django.template.loader import render_to_string
        cards_html = render_to_string('coordinates/_card_list.html', {
            'coords': first_page_items,
            'user_liked_coords': user_liked_coords,
            'user_bookmarked_coords': user_bookmarked_coords,
        }, request=request)
        return JsonResponse({
            'html': cards_html,
            'has_next': has_next,
            'next_page': page_number + 1 if has_next else None,
        })
    
    # TOP 5 랭커 데이터 (카테고리별 글 수 포함)
    from apps.rankings.models import Ranking
    from django.db.models import Count, Q as DQ
    from datetime import date
    
    top_rankings = Ranking.objects.filter(
        period_type='ALL',
        rank__gt=0,
        rank__lte=5,
        approved_posts_count__gt=0
    ).select_related('user').order_by('rank')[:5]
    
    # 각 랭커의 카테고리별 글 수 계산 (1개 쿼리로 배치 처리)
    ranker_user_ids = [r.user_id for r in top_rankings]
    category_counts_qs = Coordinate.objects.filter(
        author_id__in=ranker_user_ids,
        status=Coordinate.Status.APPROVED
    ).values('author_id', 'category').annotate(count=Count('id'))

    # {user_id: {'MUSHROOM': n, ...}} 형태로 매핑
    user_category_map = {}
    for row in category_counts_qs:
        uid = row['author_id']
        if uid not in user_category_map:
            user_category_map[uid] = {}
        user_category_map[uid][row['category']] = row['count']

    ranker_stats = []
    for ranking in top_rankings:
        cats = user_category_map.get(ranking.user_id, {})
        stats = {
            'ranking': ranking,
            'mushroom': cats.get('MUSHROOM', 0),
            'bigflower': cats.get('BIGFLOWER', 0),
            'seedling': cats.get('SEEDLING', 0),
            'total_posts': sum(cats.values()),
        }
        ranker_stats.append(stats)
    
    # 사이트 공지 (감사 메시지 등)
    from apps.core.models import SiteNotice
    try:
        site_notice = SiteNotice.objects.get(location='coordinates_list', is_active=True)
    except SiteNotice.DoesNotExist:
        site_notice = None
    
    context = {
        'coords': first_page_items,
        'query': query,
        'category': category,
        'region_filter': region_filter,
        'sort': sort,
        'categories': Coordinate.Category.choices,
        'regions': Coordinate.Region.choices,
        'ranker_stats': ranker_stats,
        'has_next': has_next,
        'page_number': page_number,
        'total_pages': total_pages,
        'total_count': total_count,
        'page_numbers': page_numbers,
        'prev_page': page_number - 1 if page_number > 1 else 0,
        'next_page_num': page_number + 1 if has_next else 0,
        'qs_prefix': qs_prefix,
        'qs_no_hidden': qs_no_hidden,
        'site_notice': site_notice,
        'user_liked_coords': user_liked_coords,
        'user_bookmarked_coords': user_bookmarked_coords,
        'hidden_words': hidden_words,
        'hidden_count': hidden_count,
        'show_hidden': show_hidden,
        'hidden_words_max': CustomUser.HIDDEN_WORDS_MAX,
        'hidden_word_maxlen': CustomUser.HIDDEN_WORD_MAXLEN,
    }
    return render(request, 'coordinates/list.html', context)


def coordinate_detail(request, pk):
    """좌표 상세"""
    from datetime import timedelta
    
    coordinate = get_object_or_404(Coordinate, pk=pk)
    
    # 미승인 글은 작성자 또는 관리자만 볼 수 있음
    if coordinate.status != Coordinate.Status.APPROVED:
        if not request.user.is_authenticated:
            messages.error(request, _('접근 권한이 없습니다.'))
            return redirect('coordinates:list')
        if coordinate.author != request.user and not request.user.is_staff:
            messages.error(request, _('접근 권한이 없습니다.'))
            return redirect('coordinates:list')
    
    # 조회수 증가
    coordinate.view_count += 1
    coordinate.save(update_fields=['view_count'])
    
    # 사용자 상호작용 상태
    user_liked = False
    user_bookmarked = False
    if request.user.is_authenticated:
        user_liked = Like.objects.filter(user=request.user, coordinate=coordinate).exists()
        user_bookmarked = Bookmark.objects.filter(user=request.user, coordinate=coordinate).exists()

    # 댓글 정렬
    from apps.comments.models import Comment
    from apps.interactions.models import CommentLike
    from django.db.models import Count

    sort = request.GET.get('sort', 'likes')  # 기본값: 좋아요순

    comments = Comment.objects.filter(
        coordinate=coordinate,
        is_deleted=False,
        parent__isnull=True  # 최상위 댓글만
    ).select_related('author').prefetch_related('replies')

    # 정렬 적용
    if sort == 'newest':
        comments = comments.order_by('-created_at')
    elif sort == 'oldest':
        comments = comments.order_by('created_at')
    else:  # likes (기본)
        # 좋아요 수로 정렬 (많은 순)
        comments = comments.annotate(
            total_likes=Count('likes')
        ).order_by('-total_likes', '-created_at')

    # 사용자가 좋아요한 댓글 ID 목록
    user_liked_comments = []
    if request.user.is_authenticated:
        user_liked_comments = list(
            CommentLike.objects.filter(
                user=request.user,
                comment__coordinate=coordinate
            ).values_list('comment_id', flat=True)
        )
    else:
        # 비회원은 세션에서 가져오기
        user_liked_comments = request.session.get('liked_comments', [])

    # 엽서 변경(너프) 제보 상태
    from datetime import timedelta

    from django.utils import timezone

    from apps.core.models import SiteSettings
    from .models import NerfReport

    nerf_settings = SiteSettings.get_settings()
    nerf_window = max(1, nerf_settings.nerf_window_days)
    nerf_since = timezone.now() - timedelta(days=nerf_window)
    # 「아직 있어요」는 반대표라 제보 수에서 뺀다
    nerf_recent = NerfReport.objects.filter(
        coordinate=coordinate, created_at__gte=nerf_since,
        change_kind__in=NerfReport.COUNTED_KINDS).count()

    # 카드와 같은 「?」 값을 상세에도 붙인다
    from .gone import attach_gone_state
    attach_gone_state([coordinate])

    if request.user.is_authenticated:
        mine = NerfReport.objects.filter(coordinate=coordinate, user=request.user).first()
    else:
        key = request.session.session_key
        mine = NerfReport.objects.filter(
            coordinate=coordinate, user__isnull=True, session_key=key
        ).first() if key else None
    my_nerf = mine is not None

    # 방금 올린 글을 보고 있는 건지 확인한다. pop 이라 새로고침하면 사라진다.
    just_created = request.session.pop('just_created_pk', None) == coordinate.pk

    context = {
        'coordinate': coordinate,
        'images': coordinate.images.all(),
        'just_created': just_created,
        'user_liked': user_liked,
        'user_bookmarked': user_bookmarked,
        'comments': comments,
        'comment_sort': sort,
        'user_liked_comments': user_liked_comments,
        'nerf_recent_count': nerf_recent,
        'nerf_threshold': max(1, nerf_settings.nerf_threshold),
        'nerf_window_days': nerf_window,
        'my_nerf_report': my_nerf,
        'my_nerf_kind': mine.change_kind if mine else '',
        # 「아직 있어요」는 제보 종류 목록에 넣지 않는다.
        # 그건 "무엇이 달라졌나" 가 아니라 "없어졌다" 에 대한 반대표라서,
        # 「?」 안내에서만 누를 수 있어야 한다.
        'nerf_kinds': [(c, l) for c, l in NerfReport.ChangeKind.choices
                       if c != NerfReport.ChangeKind.ALIVE],
        'is_nerf_owner': bool(
            request.user.is_authenticated
            and (coordinate.author_id == request.user.pk or request.user.is_staff)
        ),
    }
    return render(request, 'coordinates/detail.html', context)


def coordinate_create(request):
    """좌표 작성"""
    from datetime import datetime, time as dt_time
    
    # 클라이언트 IP 가져오기
    # X-Forwarded-For 를 믿어도 되는 이유는 nginx 가 덮어쓰기 때문이다.
    # 자세한 설명은 apps/accounts/middleware.py 의 _get_client_ip 참고.
    def get_client_ip(request):
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            ip = x_forwarded_for.split(',')[0].strip()
        else:
            ip = request.META.get('REMOTE_ADDR')
        return ip
    
    def back_to_form(msg):
        """오류를 알리고 폼으로 되돌린다. 쓴 내용은 그대로 둔다 —
        여기서 빈 폼을 주면 긴 설명을 다시 쓰게 된다."""
        messages.error(request, msg)
        return render(request, 'coordinates/create.html', {
            'categories': Coordinate.Category.choices,
            'form_data': request.POST,
        })

    if request.method == 'POST':
        title = (request.POST.get('title') or '').strip()
        postcard_name = request.POST.get('postcard_name', '')
        description = request.POST.get('description', '')
        latitude = (request.POST.get('latitude') or '').strip()
        longitude = (request.POST.get('longitude') or '').strip()
        category = request.POST.get('category', Coordinate.Category.OTHER)

        # ===== 좌표 검증 =====
        # 여기서 안 막으면 Coordinate.save() 안의 float() 에서 터진다.
        # 브라우저 required 는 붙어 있지만 붙여넣기로 '35.1도' 같은 값이
        # 들어오면 통과한다. 실제로 16번 500 이 났다.
        if not title:
            return back_to_form(_('제목을 입력해주세요.'))

        try:
            lat_f = float(latitude)
            lon_f = float(longitude)
        except (TypeError, ValueError):
            return back_to_form(
                _('위도와 경도는 숫자로 입력해주세요. 예: 37.498095 / 127.027610'))

        if not (-90 <= lat_f <= 90) or not (-180 <= lon_f <= 180):
            return back_to_form(
                _('좌표 범위를 벗어났습니다. 위도는 -90~90, 경도는 -180~180입니다.'))

        latitude, longitude = f'{lat_f:.6f}', f'{lon_f:.6f}'
        # ===== 좌표 검증 끝 =====
        
        # 비회원 처리
        guest_nickname = request.POST.get('guest_nickname', '')
        guest_password = request.POST.get('guest_password', '')
        
        if request.user.is_authenticated:
            author = request.user
            hashed_password = ''
        else:
            # 비회원 - 닉네임과 비밀번호 필수
            if not guest_nickname or not guest_password:
                return back_to_form(_('비회원은 닉네임과 비밀번호를 입력해야 합니다.'))
            author = None
            hashed_password = make_password(guest_password)
        
        # ===== 일일 업로드 제한 체크 =====
        from apps.core.models import SiteSettings
        from apps.rankings.models import Ranking
        
        settings = SiteSettings.get_settings()
        DAILY_LIMIT = settings.daily_upload_limit
        exempt_rank = settings.ranker_limit_exempt_rank
        
        # 랭커 제한 해제 체크
        is_exempt_ranker = False
        if author and exempt_rank > 0:
            # 전체 랭킹에서 현재 사용자 순위 확인
            try:
                current_ranking = Ranking.objects.filter(
                    user=author,
                    period_type=Ranking.PeriodType.ALL
                ).order_by('-period_start').first()
                
                if current_ranking and 0 < current_ranking.rank <= exempt_rank:
                    is_exempt_ranker = True
            except Exception:
                pass
        
        # 제한 체크 (랭커가 아닌 경우에만)
        if not is_exempt_ranker and DAILY_LIMIT > 0:
            today_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
            today_end = today_start + timezone.timedelta(days=1)
            
            # 오늘 이 카테고리에 올린 게시글 수 체크
            if author:
                # 회원: 사용자 기준
                today_count = Coordinate.objects.filter(
                    author=author,
                    category=category,
                    created_at__gte=today_start,
                    created_at__lt=today_end
                ).count()
            else:
                # 비회원: IP 기준 (세션에 저장)
                client_ip = get_client_ip(request)
                # 세션에 업로드 기록 저장
                upload_key = f'uploads_{category}_{timezone.now().strftime("%Y%m%d")}'
                upload_count = request.session.get(upload_key, 0)
                today_count = upload_count
            
            if today_count >= DAILY_LIMIT:
                category_label = dict(Coordinate.Category.choices).get(category, category)
                return back_to_form(_('오늘 %(category)s 카테고리에 %(limit)s개를 이미 등록했습니다. 내일 다시 시도해주세요.') % {'category': category_label, 'limit': DAILY_LIMIT})
        # ===== 제한 체크 끝 =====
        
        # 워터마크 옵션
        watermark_enabled = request.POST.get('watermark_enabled') == 'on'
        watermark_name = request.POST.get('watermark_name', '').strip()

        # 비회원의 경우 워터마크 이름 기본값 설정
        if watermark_enabled and not watermark_name and not author:
            watermark_name = guest_nickname

        # ===== 사진 검사 =====
        # 글을 만들기 전에 한다. 뒤에서 걸러내면 사진 없는 빈 글만 남는다.
        # 여기서 HEIC 는 JPEG 로 바뀌고, 눕힌 폰 사진은 세워진다.
        prepared = []
        raw_originals = []
        for image in request.FILES.getlist('images')[:5]:   # 최대 5장
            # 원본 바이트를 먼저 들고 있는다. prepare_upload 가 파일을 바꿔버린다.
            try:
                image.seek(0)
                raw = image.read()
                image.seek(0)
            except Exception:
                raw = None
            ready, err = prepare_upload(
                image, max_px=django_settings.IMAGE_MAX_PX, prefer_jpeg=True
            )
            if err:
                return back_to_form('%s (%s)' % (err, image.name))
            if ready:
                prepared.append(ready)
                raw_originals.append((raw, image.name))
        # ===== 사진 검사 끝 =====

        coordinate = Coordinate.objects.create(
            author=author,
            title=title,
            postcard_name=postcard_name,
            description=description,
            latitude=latitude,
            longitude=longitude,
            category=category,
            guest_password=hashed_password,
            status=Coordinate.Status.APPROVED,
            approved_at=timezone.now(),
            watermark_enabled=watermark_enabled,
            watermark_name=watermark_name,
        )
        
        # 비회원의 경우 세션에 업로드 기록 저장
        if not author:
            upload_key = f'uploads_{category}_{timezone.now().strftime("%Y%m%d")}'
            current_count = request.session.get(upload_key, 0)
            request.session[upload_key] = current_count + 1
        
        # 사진 이름은 글 작성시각 _ 글번호 _ 순서. 보관 원본과 같은 이름이라 짝이 맞는다.
        made = timezone.localtime(coordinate.created_at)
        for i, ready in enumerate(prepared):
            stem = '%s_%s_%s' % (made.strftime('%Y_%m_%d_%H_%M_%S'), coordinate.pk, i + 1)
            ext = os.path.splitext(getattr(ready, 'name', '') or '')[1].lower() or '.jpg'
            try:
                ready.name = stem + ext
            except Exception:
                pass
            CoordinateImage.objects.create(
                coordinate=coordinate, image=ready, order=i
            )
            raw, orig_name = raw_originals[i] if i < len(raw_originals) else (None, '')
            if raw:
                archive_original(raw, orig_name, 'coordinates', stem)

        # 랭킹 갱신 (회원인 경우)
        if author:
            update_user_ranking(author)

        messages.success(request, _('좌표가 등록되었습니다.'))
        # 방금 올렸다는 표시를 한 번만 남긴다. 상세 화면이 이걸 보고
        # 「이어서 또 올리기」 버튼을 띄운다. 주소에 ?new=1 을 붙이지 않는 이유는
        # 그 주소가 그대로 공유되면 남이 열어도 버튼이 보이기 때문이다.
        request.session['just_created_pk'] = coordinate.pk
        return redirect('coordinates:detail', pk=coordinate.pk)
    
    context = {
        'categories': Coordinate.Category.choices,
    }
    return render(request, 'coordinates/create.html', context)


# ===== 중복 글 막기 =====
#
# 중복 글이 꽤 많다. 같은 엽서를 모르고 또 올리는 경우다.
# 막지는 않는다 - 같은 자리에 엽서가 **여러 장** 있는 곳이 실제로 있어서
# (시부야 치이카와·K-BOOKS 는 0.0m 거리에 서로 다른 엽서가 3장이다)
# 좌표만으로는 중복인지 알 수 없다. 그래서 '보여주기만' 한다.
#
# 올리는 사람이 사진을 보고 직접 판단하는 게 지금 할 수 있는 가장 정확한 방법이다.

NEARBY_RADIUS_M = 300          # 기본 반경
NEARBY_MAX_RADIUS_M = 500      # '더 보기' 로 넓힐 수 있는 한계
NEARBY_LIMIT = 8               # 보여줄 글 수
NEARBY_SCAN_CAP = 60           # 거리를 재볼 후보 수 (늘려도 느려지기만 한다)

_M_PER_DEG_LAT = 111_320.0


def _haversine_m(lat1, lng1, lat2, lng2):
    """두 점 사이 거리(m). 지구를 공으로 보고 잰다 - 수백 m 에서는 오차가 무의미하다."""
    import math

    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lng2 - lng1)
    a = (math.sin(dp / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2)
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


@require_GET
def nearby_coordinates(request):
    """글 올리기 화면에서 '이 근처에 이미 올라온 글' 을 돌려준다.

    좌표 두 칸이 채워지면 화면이 조용히 불러서 사진을 보여준다.
    **아무것도 막지 않는다.** 경고도 아니다 - 올리는 사람이 보고 판단할 재료다.

    빠르게 유지하는 방법:
      1) 먼저 네모(위·경도 범위)로 DB 에서 걸러낸다. 인덱스가 걸려 있다.
      2) 네모 안의 후보 60개만 파이썬에서 거리를 재서 가까운 순으로 8개를 고른다.
    잘못된 입력에는 빈 목록을 돌려준다 - 글 쓰는 화면이 500 을 보면 안 된다.
    """
    import math

    try:
        lat = float(request.GET.get('lat', ''))
        lng = float(request.GET.get('lng', ''))
    except (TypeError, ValueError):
        return JsonResponse({'items': [], 'radius_m': NEARBY_RADIUS_M,
                             'can_widen': False})

    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or math.isnan(lat) or math.isnan(lng):
        return JsonResponse({'items': [], 'radius_m': NEARBY_RADIUS_M,
                             'can_widen': False})

    try:
        radius = int(request.GET.get('r', NEARBY_RADIUS_M))
    except (TypeError, ValueError):
        radius = NEARBY_RADIUS_M
    radius = max(50, min(radius, NEARBY_MAX_RADIUS_M))

    # 네모 범위. 극지방에서는 cos 가 0 에 가까워져 경도 폭이 터지므로 막아둔다.
    d_lat = radius / _M_PER_DEG_LAT
    cos_lat = max(0.01, math.cos(math.radians(lat)))
    d_lng = radius / (_M_PER_DEG_LAT * cos_lat)

    candidates = (Coordinate.objects
                  .filter(status=Coordinate.Status.APPROVED,
                          latitude__gte=lat - d_lat, latitude__lte=lat + d_lat,
                          longitude__gte=lng - d_lng, longitude__lte=lng + d_lng)
                  .only('id', 'title', 'postcard_name', 'category', 'latitude',
                        'longitude', 'is_nerfed', 'created_at')
                  .prefetch_related('images')
                  .order_by('-created_at')[:NEARBY_SCAN_CAP])

    labels = dict(Coordinate.Category.choices)
    found = []
    for c in candidates:
        try:
            dist = _haversine_m(lat, lng, float(c.latitude), float(c.longitude))
        except (TypeError, ValueError):
            continue
        if dist > radius:
            continue
        found.append((dist, c))

    found.sort(key=lambda pair: pair[0])

    items = []
    for dist, c in found[:NEARBY_LIMIT]:
        thumb = ''
        for im in c.images.all():            # prefetch 된 것을 쓴다 (쿼리 안 늘어난다)
            if im.image:
                thumb = im.image.url
                break
        items.append({
            'pk': c.pk,
            'title': c.postcard_name or c.title,
            'category': labels.get(c.category, c.category),
            'distance_m': round(dist),
            'thumb': thumb,
            'url': '/coordinates/%d/' % c.pk,
            'date': timezone.localtime(c.created_at).strftime('%y.%m.%d'),
            'is_nerfed': bool(c.is_nerfed),
        })

    return JsonResponse({
        'items': items,
        'radius_m': radius,
        'total': len(found),
        'can_widen': radius < NEARBY_MAX_RADIUS_M,
    })


def coordinate_edit(request, pk):
    """좌표 수정"""
    coordinate = get_object_or_404(Coordinate, pk=pk)
    
    # 권한 확인
    can_edit = False
    if request.user.is_authenticated and coordinate.author == request.user:
        can_edit = True
    
    if request.method == 'POST':
        # 비회원 비밀번호 확인
        if not can_edit and coordinate.guest_password:
            password = request.POST.get('password', '')
            if check_password(password, coordinate.guest_password):
                can_edit = True
        
        if not can_edit:
            messages.error(request, _('수정 권한이 없습니다.'))
            return redirect('coordinates:detail', pk=pk)
        
        coordinate.title = request.POST.get('title', coordinate.title)
        coordinate.postcard_name = request.POST.get('postcard_name', coordinate.postcard_name)
        coordinate.description = request.POST.get('description', coordinate.description)
        coordinate.latitude = request.POST.get('latitude', coordinate.latitude)
        coordinate.longitude = request.POST.get('longitude', coordinate.longitude)
        coordinate.category = request.POST.get('category', coordinate.category)

        # 워터마크 옵션 처리
        old_watermark_enabled = coordinate.watermark_enabled
        coordinate.watermark_enabled = request.POST.get('watermark_enabled') == 'on'
        coordinate.watermark_name = request.POST.get('watermark_name', '').strip()

        coordinate.save()

        # 기존 이미지에 워터마크 적용 (새로 활성화한 경우)
        if coordinate.watermark_enabled and not old_watermark_enabled:
            for img in coordinate.images.all():
                img.coordinate.refresh_from_db()  # DB에서 최신 값 다시 로드
                img._apply_watermark()

        # 이미지 삭제 처리
        delete_image_ids = request.POST.getlist('delete_images')
        if delete_image_ids:
            CoordinateImage.objects.filter(
                pk__in=delete_image_ids,
                coordinate=coordinate
            ).delete()
        
        # 새 이미지 추가 처리
        current_image_count = coordinate.images.count()
        new_images = request.FILES.getlist('images')
        for i, image in enumerate(new_images):
            if current_image_count + i >= 5:  # 최대 5장
                break
            CoordinateImage.objects.create(
                coordinate=coordinate,
                image=image,
                order=current_image_count + i
            )
        
        messages.success(request, _('좌표가 수정되었습니다.'))
        return redirect('coordinates:detail', pk=pk)
    
    context = {
        'coordinate': coordinate,
        'categories': Coordinate.Category.choices,
        'can_edit': can_edit,
    }
    return render(request, 'coordinates/edit.html', context)


def coordinate_delete(request, pk):
    """좌표 삭제"""
    coordinate = get_object_or_404(Coordinate, pk=pk)
    
    can_delete = False
    if request.user.is_authenticated and (coordinate.author == request.user or request.user.is_staff):
        can_delete = True
    
    if request.method == 'POST':
        # 비회원 비밀번호 확인
        if not can_delete and coordinate.guest_password:
            password = request.POST.get('password', '')
            if check_password(password, coordinate.guest_password):
                can_delete = True
        
        if not can_delete:
            messages.error(request, _('삭제 권한이 없습니다.'))
            return redirect('coordinates:detail', pk=pk)
        
        author = coordinate.author
        coordinate.delete()
        # 글이 사라지면 그 글이 받은 복사도 합계에서 빠진다
        if author:
            author.recount_copy_total()
        messages.success(request, _('좌표가 삭제되었습니다.'))
        return redirect('coordinates:list')
    
    return render(request, 'coordinates/delete_confirm.html', {
        'coordinate': coordinate,
        'can_delete': can_delete,
    })


def copy_coords(request, pk):
    """좌표 복사 API - 복사 카운트 증가 (30분 제한)"""
    from django.db.models import F
    import time
    from apps.interactions.models import Notification
    
    coordinate = get_object_or_404(Coordinate, pk=pk)
    
    # 세션에서 마지막 복사 시간 확인 (좌표별로 추적)
    copy_times_key = 'copy_times'
    copy_times = request.session.get(copy_times_key, {})
    
    current_time = time.time()
    last_copy_time = copy_times.get(str(pk), 0)
    time_diff = current_time - last_copy_time
    
    # 30분 = 1800초
    count_incremented = False
    if time_diff >= 1800:
        # 30분이 지났으면 카운트 증가
        old_count = coordinate.copy_count
        Coordinate.objects.filter(pk=pk).update(copy_count=F('copy_count') + 1)
        coordinate.refresh_from_db()
        new_count = coordinate.copy_count
        
        # 글쓴이가 받은 복사 합계도 같이 올린다.
        # 랭킹을 다시 계산하면 한 번에 9쿼리라 복사처럼 자주 눌리는 곳엔 못 붙인다.
        # UPDATE 한 줄이면 피크민 머리/마릿수를 화면에서 바로 계산할 수 있다.
        if coordinate.author_id and coordinate.status == Coordinate.Status.APPROVED:
            from apps.accounts.models import CustomUser
            author = coordinate.author
            before = author.copy_total
            CustomUser.objects.filter(pk=coordinate.author_id).update(
                copy_total=F('copy_total') + 1
            )
            after = before + 1
            # 머리가 새로 열리면 알려준다
            for step, label in ((CustomUser.PIKMIN_BUD_AT, _('봉오리')),
                                (CustomUser.PIKMIN_FLOWER_AT, _('꽃'))):
                if before < step <= after:
                    Notification.objects.create(
                        recipient=author,
                        actor=None,
                        notification_type=Notification.NotificationType.COPY_MILESTONE,
                        coordinate=coordinate,
                        message=_('받은 복사가 %(step)s회를 넘었어요. 피크민 머리에 %(label)s이(가) 폈습니다!') % {
                            'step': f'{step:,}', 'label': label}
                    )
                    break

        # 마일스톤 알림 (5, 10, 50, 100, 500, 1000)
        milestones = [5, 10, 50, 100, 500, 1000]
        for milestone in milestones:
            if old_count < milestone <= new_count and coordinate.author:
                Notification.objects.create(
                    recipient=coordinate.author,
                    actor=None,
                    notification_type=Notification.NotificationType.COPY_MILESTONE,
                    coordinate=coordinate,
                    message=_("'%(title)s'이(가) 📋 %(milestone)s회 복사되었어요!") % {'title': coordinate.title, 'milestone': milestone}
                )
                break  # 한 번에 하나의 마일스톤만
        
        # 세션에 현재 시간 저장
        copy_times[str(pk)] = current_time
        request.session[copy_times_key] = copy_times
        count_incremented = True
    else:
        coordinate.refresh_from_db()
    
    return JsonResponse({
        'coords': f"{coordinate.latitude}, {coordinate.longitude}",
        'latitude': str(coordinate.latitude),
        'longitude': str(coordinate.longitude),
        'copy_count': coordinate.copy_count,
        'count_incremented': count_incremented,
    })

def map_view(request):
    """지도 탐색 페이지 - Leaflet + OpenStreetMap

    승인된 좌표 전부를 한 번에 내려준다. 2,500개가 넘으므로 여기서 한 글자라도
    줄이는 게 그대로 체감된다. 2026-11-17 에 세 가지를 고쳤다.

    1. 쿼리가 2,526개였다. 좌표 하나마다 `coord.images.first()` 를 따로 물어봤다
       (N+1). SQL 자체는 1ms 인데 2,523번 왕복하느라 1.2초가 걸렸다.
       -> 사진은 한 번에 모아 온다. 쿼리 3개.
    2. HTML 이 790KB 였다. `category_display`·`region_display` 처럼 종류가
       4개·십여 개뿐인 값을 2,523번 반복해 넣었다.
       -> 코드만 보내고, 이름표는 아래 `label` 묶음으로 한 번만 보낸다.
    3. 키 이름도 짧게 줄였다 (`category` -> `c` 등). 2,523번 반복되는 글자다.
    """
    import json

    coordinates = (Coordinate.objects
                   .filter(status=Coordinate.Status.APPROVED)
                   .only('id', 'title', 'latitude', 'longitude', 'category',
                         'region', 'copy_count', 'like_count'))

    # 카테고리 필터
    category = request.GET.get('category', '')
    if category:
        coordinates = coordinates.filter(category=category)

    # 가려둔 말이 든 글은 지도에서도 뺀다. 목록에서만 빼면 지도를 열었을 때
    # 그대로 나와서, 가린 게 아니라 고장 난 걸로 보인다.
    # 쿼리는 안 늘어난다 (exclude 는 같은 쿼리에 조건이 붙는다). 가린 사람만
    # 개수를 세느라 하나를 더 쓴다.
    from .hidden import hidden_words_of, exclude_hidden
    hidden_words = hidden_words_of(request)
    before_hide = coordinates.count() if hidden_words else 0
    coordinates = exclude_hidden(coordinates, hidden_words)

    coord_list = list(coordinates)
    hidden_count = (before_hide - len(coord_list)) if hidden_words else 0

    # 글마다 첫 사진 하나. 한 번의 쿼리로 모아 온다 (예전엔 글 수만큼 물어봤다)
    first_image = {}
    pks = [c.pk for c in coord_list]
    if pks:
        rows = (CoordinateImage.objects
                .filter(coordinate_id__in=pks)
                .order_by('coordinate_id', 'order', 'created_at')
                .values_list('coordinate_id', 'image'))
        for coord_id, name in rows:
            if coord_id not in first_image and name:
                first_image[coord_id] = name

    # 사진 경로는 전부 'coordinates/' 아래다. 앞부분은 한 번만 보내고
    # 글마다는 파일 이름만 넣는다 (2,523번 반복되던 19글자를 뺀다).
    img_prefix = '%scoordinates/' % django_settings.MEDIA_URL
    markers_data = []
    for coord in coord_list:
        name = first_image.get(coord.pk)
        if name:
            name = name[len('coordinates/'):] if name.startswith('coordinates/') else \
                   django_settings.MEDIA_URL + name
        markers_data.append({
            'i': coord.pk,
            't': coord.title,
            'a': float(coord.latitude),
            'o': float(coord.longitude),
            'c': coord.category,
            'r': coord.region or '',
            'm': name or None,
            'p': coord.copy_count,
            'l': coord.like_count,
        })

    # 이름표는 한 번만 보낸다. 예전엔 글마다 같은 문자열이 따라붙었다.
    # choices 의 label 은 gettext_lazy 객체라 str() 로 풀어야 JSON 이 된다.
    labels = {
        'category': {k: str(v) for k, v in Coordinate.Category.choices},
        'region': {k: str(v) for k, v in Coordinate.Region.choices},
    }

    context = {
        'markers_json': json.dumps(markers_data, ensure_ascii=False,
                                   separators=(',', ':')),
        'labels_json': json.dumps(labels, ensure_ascii=False,
                                  separators=(',', ':')),
        'img_prefix': img_prefix,
        'categories': Coordinate.Category.choices,
        'category': category,
        'hidden_count': hidden_count,
    }
    return render(request, 'coordinates/map.html', context)


# ===== 엽서 변경(너프) 제보 =====

@require_POST
def toggle_nerf_report(request, pk):
    """엽서가 바뀌었다는 제보 토글. 정해진 기간 안에 기준 인원을 넘으면 [너프됨] 표시"""
    from datetime import timedelta

    from django.utils import timezone

    from apps.core.models import SiteSettings
    from apps.interactions.models import Notification
    from .models import NerfReport

    coordinate = get_object_or_404(Coordinate, pk=pk)
    # 맨 앞 값을 쓰는 근거는 apps/accounts/middleware.py 의 _get_client_ip 참고.
    ip = request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip() \
        or request.META.get('REMOTE_ADDR')

    valid_kinds = {code for code, _label in NerfReport.ChangeKind.choices}
    kind = (request.POST.get('kind') or '').strip().upper()
    if kind not in valid_kinds:
        kind = NerfReport.ChangeKind.PHOTO

    if request.user.is_authenticated:
        existing = NerfReport.objects.filter(coordinate=coordinate, user=request.user).first()
    else:
        if not request.session.session_key:
            request.session.save()
        existing = NerfReport.objects.filter(
            coordinate=coordinate, user__isnull=True, session_key=request.session.session_key
        ).first()

    if existing and existing.change_kind == kind:
        # 같은 걸 또 누르면 제보 취소
        existing.delete()
        reported = False
    elif existing:
        # 다른 걸 골랐으면 제보 내용만 바꾼다 (표는 그대로 1개)
        existing.change_kind = kind
        existing.save(update_fields=['change_kind'])
        reported = True
    else:
        NerfReport.objects.create(
            coordinate=coordinate,
            user=request.user if request.user.is_authenticated else None,
            session_key='' if request.user.is_authenticated else request.session.session_key,
            ip_address=ip,
            change_kind=kind,
        )
        reported = True

    settings_obj = SiteSettings.get_settings()
    threshold = max(1, settings_obj.nerf_threshold)
    window = max(1, settings_obj.nerf_window_days)
    since = timezone.now() - timedelta(days=window)

    # 「아직 있어요」는 반대표라 제보 수에서 뺀다.
    # 안 빼면 멀쩡하다고 말한 사람이 [너프됨]을 켜는 꼴이 된다.
    counted = NerfReport.objects.filter(
        coordinate=coordinate, change_kind__in=NerfReport.COUNTED_KINDS)
    recent = counted.filter(created_at__gte=since).count()
    total = counted.count()

    was_nerfed = coordinate.is_nerfed
    # 자동 계산은 **켜기만** 한다. 끄지 않는다.
    # 예전에는 recent >= threshold 를 그대로 덮어썼다. 그래서 운영자가 제보를
    # 보고 손으로 켜둔 표시가, 그 뒤에 들어온 제보 한 건 때문에 도로 꺼졌다.
    # 기준이 "최근 7일 안에 3건" 이라 제보가 날짜별로 흩어져 있으면 창 안에는
    # 1건뿐이기 때문이다 — 제보가 늘었는데 표시가 사라지는 거꾸로 된 동작이다.
    # 2026-11-17 에 93개를 켰는데 #1606(멘카우레 피라미드) 하나가 이렇게 꺼졌다.
    # [너프됨]은 "사진이 바뀌었다" 는 사실이라 시간이 지난다고 되돌아가지 않는다.
    # 끄는 것은 관리자 화면의 「제보 지우고 표시 끄기」(change_apply 의 clear)가 한다.
    is_nerfed = was_nerfed or (recent >= threshold)

    Coordinate.objects.filter(pk=coordinate.pk).update(
        nerf_report_count=total,
        is_nerfed=is_nerfed,
        nerfed_at=timezone.now() if (is_nerfed and not was_nerfed) else coordinate.nerfed_at,
    )

    # 처음 표시될 때 작성자에게 알림
    if is_nerfed and not was_nerfed and coordinate.author:
        Notification.objects.create(
            recipient=coordinate.author,
            actor=request.user if request.user.is_authenticated else None,
            notification_type=Notification.NotificationType.NERF,
            coordinate=coordinate,
            message=_("'%(title)s'의 엽서가 바뀌었다는 제보가 %(count)d건 모여 [너프됨]으로 표시되었어요") % {
                'title': coordinate.title, 'count': recent
            },
        )

    # 운영자에게 메일로 알린다 (제보가 들어온 경우만, 취소는 안 보낸다).
    # 백그라운드로 보내므로 이 응답은 기다리지 않는다.
    if reported:
        try:
            from apps.core.mail import notify_nerf_report
            kind_labels = dict(NerfReport.ChangeKind.choices)
            counts = (
                NerfReport.objects.filter(coordinate=coordinate)
                .values('change_kind').annotate(n=Count('id')).order_by('-n')
            )
            breakdown = [(kind_labels.get(c['change_kind'], c['change_kind']), c['n'])
                         for c in counts]
            fresh = NerfReport.objects.filter(coordinate=coordinate).order_by('-created_at')
            mine = existing if existing else fresh.first()
            notify_nerf_report(mine, breakdown, changed=bool(existing))
        except Exception:
            logger.exception('제보 알림 메일 준비 실패 (제보는 저장됨) coord=%s', coordinate.pk)

    return JsonResponse({
        'reported': reported,
        'kind': kind if reported else '',
        'recent_count': recent,
        'total_count': total,
        'is_nerfed': is_nerfed,
        'threshold': threshold,
        'window_days': window,
    })


@require_POST
def clear_nerf_report(request, pk):
    """작성자나 관리자가 [너프됨] 표시를 해제 (사진을 새로 올렸을 때)"""
    from .models import NerfReport

    coordinate = get_object_or_404(Coordinate, pk=pk)

    is_owner = (
        request.user.is_authenticated
        and coordinate.author_id == request.user.pk
    )
    if not (is_owner or (request.user.is_authenticated and request.user.is_staff)):
        return JsonResponse({'error': _('글 작성자만 해제할 수 있습니다.')}, status=403)

    NerfReport.objects.filter(coordinate=coordinate).delete()
    Coordinate.objects.filter(pk=coordinate.pk).update(
        nerf_report_count=0, is_nerfed=False, nerfed_at=None
    )
    return JsonResponse({'ok': True, 'is_nerfed': False, 'recent_count': 0})
