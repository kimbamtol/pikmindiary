"""
URL configuration for pikmin-diary project.
"""
import os
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.contrib.sitemaps.views import sitemap
from django.views.generic import TemplateView
from apps.core.seo import sitemaps

# 관리자 URL 은 .env 에서 읽는다.
#
# 아래 기본값은 일부러 쓸모없는 자리표시자다. 이 파일은 공개 저장소에
# 올라가므로, 여기에 진짜 주소를 적어두면 저장소를 보는 누구나 관리자
# 문이 어디인지 알게 된다. 2026-12-02 까지 실제로 그 상태였고, 같은 날
# /.env 와 /.git 을 훑는 요청이 하루 900건 들어오는 것도 확인했다.
# .env 를 안 읽으면 관리자 화면은 아무도 모르는 자리에 붙어 열리지 않는다.
ADMIN_URL = os.getenv('ADMIN_URL', 'admin-url-not-configured')
DJANGO_ADMIN_URL = os.getenv('DJANGO_ADMIN_URL', 'django-admin-not-configured')

urlpatterns = [
    # Django Admin (기본 관리자)
    path(f'{DJANGO_ADMIN_URL}/', admin.site.urls),
    
    # 랜딩 페이지 및 코어 기능
    path('', include('apps.core.urls')),
    
    # 인증 (django-allauth)
    path('accounts/', include('allauth.urls')),
    path('accounts/', include('apps.accounts.urls')),
    
    # 좌표 게시글
    path('coordinates/', include('apps.coordinates.urls')),
    
    # 댓글
    path('comments/', include('apps.comments.urls')),
    
    # 상호작용 (좋아요, 북마크, 유효성 평가)
    path('interactions/', include('apps.interactions.urls')),
    
    # 신고
    path('reports/', include('apps.reports.urls')),
    
    # 랭킹
    path('rankings/', include('apps.rankings.urls')),
    
    # 농사 게시판
    path('farming/', include('apps.farming.urls')),
    path('brag/', include('apps.brag.urls')),
    
    # 관리자 대시보드
    path(f'{ADMIN_URL}/', include('apps.admin_panel.urls')),
    
    # SEO - 사이트맵 & robots.txt
    path('sitemap.xml', sitemap, {'sitemaps': sitemaps}, name='sitemap'),
    path('robots.txt', TemplateView.as_view(
        template_name='robots.txt',
        content_type='text/plain'
    )),
]

# 개발 환경에서 미디어 파일 서빙
# PREVIEW_MEDIA=1 은 로컬 미리보기 서버 전용 (운영에서는 nginx가 /media/를 담당)
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
elif os.getenv('PREVIEW_MEDIA') == '1':
    # 로컬 미리보기 서버 전용 (DEBUG=False라 static() 헬퍼가 동작하지 않음)
    from django.urls import re_path
    from django.views.static import serve as _serve
    urlpatterns += [
        re_path(r'^media/(?P<path>.*)$', _serve, {'document_root': settings.MEDIA_ROOT}),
    ]
