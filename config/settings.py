import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def load_env_file(path):
    # Локальный файл .env: строки вида ИМЯ=значение. Уже заданные
    # переменные окружения (например, на сервере) не перезаписываются.
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        name, value = line.split('=', 1)
        os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


load_env_file(BASE_DIR / '.env')


def env(name, default=''):
    return os.environ.get(name, default)


SECRET_KEY = env('SECRET_KEY', 'django-insecure-p&86)zh=u!frq0_+g-5fb-ig%nqv^azwjt5164$s200bt4&1c*')

DEBUG = env('DEBUG', '1') == '1'

ALLOWED_HOSTS = env('ALLOWED_HOSTS', '*').split(',')


INSTALLED_APPS = [
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'rest_framework',
    'rest_framework.authtoken',
    'corsheaders',
    'core',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.middleware.common.CommonMiddleware',
]

ROOT_URLCONF = 'config.urls'

WSGI_APPLICATION = 'config.wsgi.application'


DATABASE_URL = env('DATABASE_URL')

if not DATABASE_URL:
    raise ImproperlyConfigured(
        'Не задана строка подключения к базе. Добавьте DATABASE_URL в файл .env '
        '(пример в .env.example).'
    )

db = dj_database_url.parse(DATABASE_URL, conn_max_age=0)
if db['ENGINE'].endswith('postgresql'):
    # Neon работает через пулер: серверные курсоры и подготовленные запросы ему не подходят.
    db['DISABLE_SERVER_SIDE_CURSORS'] = True
    db.setdefault('OPTIONS', {})['prepare_threshold'] = None
DATABASES = {'default': db}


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


LANGUAGE_CODE = 'ru'

TIME_ZONE = 'Asia/Bishkek'

USE_I18N = True

USE_TZ = True


if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')


REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.TokenAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],
}

CORS_ALLOW_ALL_ORIGINS = True

DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {'class': 'logging.StreamHandler'},
    },
    'loggers': {
        'django.request': {'handlers': ['console'], 'level': 'ERROR'},
    },
}
