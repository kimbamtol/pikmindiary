"""
Django settings for pikmin-diary project.
피크민 블룸 좌표 제보 커뮤니티
"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv('SECRET_KEY', 'django-insecure-dev-key-change-in-production')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.getenv('DEBUG', 'True').lower() == 'true'

ALLOWED_HOSTS = os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')


# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.sites',
    'django.contrib.sitemaps',  # SEO sitemap
    'django.contrib.humanize',  # 복사 수에 천 단위 쉼표
    
    # Third party apps
    'allauth',
    'allauth.account',
    'allauth.socialaccount',
    'allauth.socialaccount.providers.google',
    'django_htmx',
    
    # Local apps
    'apps.core',
    'apps.accounts',
    'apps.coordinates',
    'apps.interactions',
    'apps.comments',
    'apps.reports',
    'apps.rankings',
    'apps.admin_panel',
    'apps.farming',
    'apps.brag',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'allauth.account.middleware.AccountMiddleware',
    'django_htmx.middleware.HtmxMiddleware',
    'apps.accounts.middleware.BanCheckMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'apps.core.context_processors.design_beta',
                'apps.core.context_processors.list_density',
                'apps.core.context_processors.list_paging',
                'apps.core.context_processors.canonical_url',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


# Database
# https://docs.djangoproject.com/en/5.0/ref/settings/#databases
# SQLite 는 기본이 journal_mode=delete 다. 그 모드에서는 누가 쓰는 동안 읽기가
# 전부 막히고, 읽는 동안에는 쓰기가 막힌다. 2026-12-02 에 쌓인 사진 2,900장의
# 작은 사진을 만들다가 「database is locked」를 374번 봤다. 사람이 글을 쓰는
# 순간 다른 사람의 화면이 밀리는 것도 같은 원인이다.
#
# WAL 은 바뀐 내용을 옆 파일(db.sqlite3-wal)에 먼저 적어서 읽기와 쓰기가 서로
# 기다리지 않는다. 쓰기끼리는 여전히 한 번에 한 명이다.
#
# journal_mode 는 DB 파일 자체에 적히므로 한 번 바꾸면 남는다. 그래도 여기에
# 적어두는 이유는 두 가지다.
#   1. 테스트 DB 처럼 새로 만들어지는 파일에도 똑같이 붙는다
#   2. DB 를 복사해 가거나 새로 받아도 설정이 따라온다
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
        'OPTIONS': {
            'init_command': (
                'PRAGMA journal_mode=WAL;'
                # 커밋마다 디스크에 확실히 쓴다. WAL 로 바꾸면서 속도를 더 얻으려고
                # NORMAL 로 낮추는 설정이 흔하지만, 그러면 전원이 갑자기 꺼질 때
                # 마지막 몇 건이 사라질 수 있다. 막으려던 건 느림이 아니라
                # 잠김이고, 글 한 건은 되돌릴 수 없으니 FULL 을 유지한다.
                'PRAGMA synchronous=FULL;'
                'PRAGMA temp_store=MEMORY;'
                # wal 파일이 약 1MB 를 넘으면 본 파일로 옮긴다. 안 하면 계속 커진다.
                'PRAGMA wal_autocheckpoint=256;'
            ),
            # 쓰기 트랜잭션은 시작할 때 바로 쓰기 자리를 잡는다. 기본값(DEFERRED)은
            # 읽다가 쓰려는 순간에야 자리를 달라고 하는데, 그 사이 남이 먼저
            # 잡아버리면 기다리지도 못하고 즉시 「database is locked」가 난다.
            'transaction_mode': 'IMMEDIATE',
            # 남이 쓰는 중이면 20초까지 기다린다 (Django 기본값은 5초).
            'timeout': 20,
        },
    }
}

# PostgreSQL 설정 (운영 환경용)
# DATABASES = {
#     'default': {
#         'ENGINE': 'django.db.backends.postgresql',
#         'NAME': os.getenv('DB_NAME', 'pikmin_diary'),
#         'USER': os.getenv('DB_USER', 'postgres'),
#         'PASSWORD': os.getenv('DB_PASSWORD', ''),
#         'HOST': os.getenv('DB_HOST', 'localhost'),
#         'PORT': os.getenv('DB_PORT', '5432'),
#     }
# }


# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
LANGUAGE_CODE = 'ko'
TIME_ZONE = 'Asia/Seoul'
USE_I18N = False
USE_TZ = True


# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

# WhiteNoise 설정
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

# Media files (Uploaded images)
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# 이미지 업로드 제한
MAX_UPLOAD_SIZE = 5 * 1024 * 1024  # 5MB
ALLOWED_IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp']


# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'


# Custom User Model
AUTH_USER_MODEL = 'accounts.CustomUser'


# Django Allauth 설정
SITE_ID = 1

# 운영자 알림 메일 본문에서 쓰는 절대 주소 (사진·링크)
SITE_URL = os.getenv('SITE_URL', 'https://pikmindiary.com')

# 업로드된 사진의 원본 보관 폴더.
# media/ 안에 두면 nginx 가 /media/ 를 통째로 열어두고 있어서 누구나 받아갈 수 있다.
# 원본에는 촬영 위치(EXIF)가 남아 있을 수 있으므로 반드시 media 바깥에 둔다.
IMAGE_ORIGINALS_ROOT = BASE_DIR / 'image_originals'

# 사이트가 내보내는 사진 규격
IMAGE_MAX_PX = int(os.getenv('IMAGE_MAX_PX', '1280'))
IMAGE_QUALITY = int(os.getenv('IMAGE_QUALITY', '82'))

# 목록 카드에 쓰는 작은 사진.
# 카드 칸을 실제로 재보니 제일 클 때가 271px 였고(PC 1920), 고해상도 화면까지
# 쳐도 534px 면 충분했다(2026-12-02 측정). 원본 1023px 을 그대로 내보내면
# 절반 이상이 그냥 버려진다. 560 이면 어느 화면에서도 눈에 보이는 손실이 없다.
# 한 쪽에 카드가 24~30장이라 장당 70KB 를 아끼면 쪽당 2MB 가 줄어든다.
CARD_THUMB_PX = int(os.getenv('CARD_THUMB_PX', '560'))
CARD_THUMB_QUALITY = int(os.getenv('CARD_THUMB_QUALITY', '78'))

# 프로필 사진은 이름 옆 동그라미로 쓰인다. 제일 크게 나오는 곳이 프로필 화면의
# 160px 정도라 512 면 고해상도 화면에서도 남는다. 1280 으로 두면 장당 4배를 받는다.
PROFILE_MAX_PX = int(os.getenv('PROFILE_MAX_PX', '512'))

AUTHENTICATION_BACKENDS = [
    'django.contrib.auth.backends.ModelBackend',
    'allauth.account.auth_backends.AuthenticationBackend',
]

ACCOUNT_LOGIN_ON_GET = True
ACCOUNT_LOGOUT_ON_GET = True
ACCOUNT_EMAIL_REQUIRED = True
ACCOUNT_USERNAME_REQUIRED = False
ACCOUNT_AUTHENTICATION_METHOD = 'email'
ACCOUNT_EMAIL_VERIFICATION = 'none'  # 이메일 인증 비활성화 (간단하게)

LOGIN_REDIRECT_URL = '/coordinates/'
LOGOUT_REDIRECT_URL = '/'

# Google OAuth 설정 (환경변수로 관리)
SOCIALACCOUNT_PROVIDERS = {
    'google': {
        'APP': {
            'client_id': os.getenv('GOOGLE_CLIENT_ID', ''),
            'secret': os.getenv('GOOGLE_CLIENT_SECRET', ''),
            'key': ''
        },
        'SCOPE': [
            'profile',
            'email',
        ],
        'AUTH_PARAMS': {
            'access_type': 'online',
        }
    }
}

# 소셜 로그인 시 자동으로 닉네임 생성
SOCIALACCOUNT_AUTO_SIGNUP = True


# 서버 기본 위치 (한국 서울)
DEFAULT_LOCATION = {
    'latitude': 37.5665,
    'longitude': 126.9780,
}


# 랭킹 점수 설정
RANKING_SCORE = {
    'approved_post': 10,   # 승인된 글 작성
    'like_received': 2,    # 받은 좋아요 (좌표)
    'valid_feedback': 3,   # 받은 VALID 피드백
    'invalid_feedback': -5, # 받은 INVALID 피드백
    'farming_like': 10,    # 농사 일지 좋아요
}

# 에러 알림 메일
ADMINS = [('Tori', os.getenv('ADMIN_EMAIL', ''))]
SERVER_EMAIL = os.getenv('NAVER_EMAIL', '')

EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = 'smtp.naver.com'
EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_HOST_USER = os.getenv('NAVER_EMAIL', '')
EMAIL_HOST_PASSWORD = os.getenv('NAVER_EMAIL_PASSWORD', '')

# IP 직접 접속 등 봇 스캔 에러 메일 차단
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'null': {
            'class': 'logging.NullHandler',
        },
    },
    'loggers': {
        'django.security.DisallowedHost': {
            'handlers': ['null'],
            'propagate': False,
        },
    },
}
