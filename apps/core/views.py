"""Core views - 랜딩 페이지 및 안내 페이지"""
from django.shortcuts import render, redirect
from django.http import JsonResponse
from django.conf import settings
from django.contrib import messages
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST, require_http_methods
from django.utils import timezone

from .models import Suggestion


def landing_page(request):
    """랜딩 페이지 - 서버 위치 기준 계절/날씨 UI"""
    from apps.rankings.models import Ranking

    month_start = timezone.now().date().replace(day=1)
    top_contributors = Ranking.objects.filter(
        period_type=Ranking.PeriodType.MONTHLY,
        period_start=month_start,
        approved_posts_count__gt=0
    ).select_related('user').order_by('rank')[:3]

    context = {
        'default_location': settings.DEFAULT_LOCATION,
        'top_contributors': top_contributors,
        'current_month': month_start,
    }
    return render(request, 'core/landing.html', context)


def guide_page(request):
    """사이트 안내 페이지"""
    return render(request, 'core/guide.html')


def mypage_guide(request):
    """마이페이지 시스템 안내 페이지"""
    return render(request, 'core/mypage_guide.html')


def default_location(request):
    """기본 위치 API (서버 위치 반환)"""
    return JsonResponse({
        'latitude': settings.DEFAULT_LOCATION['latitude'],
        'longitude': settings.DEFAULT_LOCATION['longitude'],
    })


@require_http_methods(["GET", "POST"])
def suggestion_form(request):
    """운영자에게 건의하기 폼"""
    if request.method == 'POST':
        category = request.POST.get('category', 'OTHER')
        title = request.POST.get('title', '').strip()
        content = request.POST.get('content', '').strip()
        
        if not title or not content:
            messages.error(request, _('제목과 내용을 입력해주세요.'))
            return render(request, 'core/suggestion_form.html', {
                'categories': Suggestion.Category.choices,
            })
        
        suggestion_data = {
            'category': category,
            'title': title,
            'content': content,
        }
        
        if request.user.is_authenticated:
            suggestion_data['author'] = request.user
        else:
            guest_nickname = request.POST.get('guest_nickname', '익명').strip()
            email = request.POST.get('email', '').strip()
            suggestion_data['guest_nickname'] = guest_nickname or '익명'
            suggestion_data['email'] = email
        
        suggestion = Suggestion.objects.create(**suggestion_data)

        # 운영자에게 메일 알림
        try:
            from django.core.mail import mail_admins
            writer = suggestion.writer_name
            mail_admins(
                f'[건의] {suggestion.get_category_display()} - {title}',
                f'작성자: {writer}\n카테고리: {suggestion.get_category_display()}\n\n{content}',
            )
        except Exception:
            pass

        messages.success(request, _('건의사항이 성공적으로 접수되었습니다!'))
        return redirect('core:suggestion_done')
    
    return render(request, 'core/suggestion_form.html', {
        'categories': Suggestion.Category.choices,
    })


def suggestion_done(request):
    """건의 완료 페이지"""
    return render(request, 'core/suggestion_done.html')

# ===== 새 디자인(수첩) 체험 =====

UI_COOKIE = 'pd_ui'
UI_NOTEBOOK = 'notebook'
UI_CLASSIC = 'classic'
COOKIE_MAX_AGE = 60 * 60 * 24 * 180      # 디자인 선택 180일 유지


def _safe_next(request, default_name='coordinates:list'):
    """열린 리다이렉트 방지: 같은 사이트 경로만 허용"""
    from django.urls import reverse
    from django.utils.http import url_has_allowed_host_and_scheme

    nxt = request.GET.get('next') or request.POST.get('next') or ''
    if nxt and url_has_allowed_host_and_scheme(
        nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return nxt
    return reverse(default_name)


def _beta_enabled():
    from .models import SiteSettings
    try:
        return SiteSettings.get_settings().design_beta_enabled
    except Exception:
        return False


def design_beta_on(request):
    """수첩 디자인으로 전환 (기본값)"""
    response = redirect(_safe_next(request))
    if _beta_enabled():
        response.set_cookie(
            UI_COOKIE, UI_NOTEBOOK, max_age=COOKIE_MAX_AGE,
            samesite='Lax', secure=request.is_secure()
        )
    return response


def design_beta_off(request):
    """기존 디자인으로 전환"""
    response = redirect(_safe_next(request))
    response.set_cookie(
        UI_COOKIE, UI_CLASSIC, max_age=COOKIE_MAX_AGE,
        samesite='Lax', secure=request.is_secure()
    )
    return response


@require_POST
def set_list_density(request):
    """목록 보기 방식 저장 - 회원은 계정에, 비회원은 쿠키에"""
    from apps.accounts.models import CustomUser

    value = request.POST.get('density', '')
    if value not in dict(CustomUser.ListDensity.choices):
        return JsonResponse({'ok': False, 'error': '알 수 없는 보기 방식입니다.'}, status=400)

    response = JsonResponse({'ok': True, 'density': value})
    response.set_cookie(
        'pd_density', value, max_age=COOKIE_MAX_AGE,
        samesite='Lax', secure=request.is_secure()
    )
    if request.user.is_authenticated:
        # 기기를 옮겨도 따라오도록 계정에도 남긴다
        CustomUser.objects.filter(pk=request.user.pk).update(list_density=value)
    return response


@require_POST
def set_hidden_words(request):
    """목록과 지도에서 가릴 말 저장 - 회원 전용

    쿠키를 안 쓰는 이유: 공용 PC 에서 남이 가려둔 말이 그대로 남는다.
    밀도·쪽수는 그래도 괜찮은 취향이지만, 무엇을 보기 싫어하는지는 다르다.

    보낸 목록으로 통째로 바꾼다. 하나씩 더하고 빼는 방식은 두 탭에서 동시에
    만지면 한쪽이 조용히 사라진다.

    돌려줄 때 말마다 지금 몇 건에 걸리는지 같이 준다. 0건이면 0건이라고
    말해줘야 한다. 걸리는 줄 알고 안심하다가 그대로 보게 되는 게 제일 나쁘다.
    """
    from apps.accounts.models import CustomUser
    from apps.coordinates.hidden import count_for_word

    if not request.user.is_authenticated:
        return JsonResponse(
            {'ok': False, 'error': '로그인한 뒤에 쓸 수 있습니다.'}, status=403)

    raw = request.POST.get('words', '')
    words = []
    for piece in raw.split(','):
        word = piece.strip()
        if not word or word in words:
            continue
        if len(word) > CustomUser.HIDDEN_WORD_MAXLEN:
            return JsonResponse({
                'ok': False,
                'error': '한 번에 %d글자까지 넣을 수 있습니다.' % CustomUser.HIDDEN_WORD_MAXLEN,
            }, status=400)
        words.append(word)

    if len(words) > CustomUser.HIDDEN_WORDS_MAX:
        return JsonResponse({
            'ok': False,
            'error': '가릴 말은 %d개까지입니다.' % CustomUser.HIDDEN_WORDS_MAX,
        }, status=400)

    CustomUser.objects.filter(pk=request.user.pk).update(hidden_words=','.join(words))
    return JsonResponse({
        'ok': True,
        'words': [{'word': w, 'count': count_for_word(w)} for w in words],
    })


@require_POST
def set_list_paging(request):
    """목록 넘기기 방식 저장 - 회원은 계정에, 비회원은 쿠키에"""
    from apps.accounts.models import CustomUser

    value = request.POST.get('paging', '')
    if value not in dict(CustomUser.ListPaging.choices):
        return JsonResponse({'ok': False, 'error': '알 수 없는 넘기기 방식입니다.'}, status=400)

    response = JsonResponse({'ok': True, 'paging': value})
    response.set_cookie(
        'pd_paging', value, max_age=COOKIE_MAX_AGE,
        samesite='Lax', secure=request.is_secure()
    )
    if request.user.is_authenticated:
        CustomUser.objects.filter(pk=request.user.pk).update(list_paging=value)
    return response
