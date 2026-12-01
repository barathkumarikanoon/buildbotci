import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from django.contrib.messages import constants as message_levels
from django.core.exceptions import ImproperlyConfigured

from ciweb import envfile
from ciweb.db import database_from_url

BASE_DIR  = Path(__file__).resolve().parent.parent
TESTING   = 'test' in sys.argv[1:2] or os.environ.get('CIWEB_TESTING') == '1'
if not TESTING:
    envfile.load()


def required(name, test_value = '', may_be_empty = False):
    """A setting that has no default: the site refuses to start without it (the unit tests get a fixed value).
    `may_be_empty`: the line has to be in the settings file, but its value may be empty (a feature that is off)."""
    value = os.environ.get(name)
    if value or (may_be_empty and value is not None):
        return value
    if TESTING:
        return test_value
    raise ImproperlyConfigured('%s is not set. Put it in the settings file (the one CI_ENV names).' % name)


SECRET_KEY = required('CI_UI_SECRET', 'test-only-secret-key-that-is-never-used-in-production')   # a long random value: it signs the login cookies

DEBUG      = required('CI_UI_DEBUG', '0') == '1'
PUBLIC_URL = required('CI_UI_URL')
_public    = urlsplit(PUBLIC_URL)

ALLOWED_HOSTS = ['localhost', '127.0.0.1', '[::1]'] + ([_public.hostname] if _public.hostname else []) \
    + [h.strip() for h in required('CI_UI_ALLOWED_HOSTS', may_be_empty = True).split(',') if h.strip()]
CSRF_TRUSTED_ORIGINS = ['%s://%s' % (_public.scheme, _public.netloc)] if _public.scheme and _public.netloc else []

INSTALLED_APPS = [
    'ciweb',
    'ciweb.accounts',
    'ciweb.repos',
    'ciweb.runs',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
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
]

ROOT_URLCONF     = 'ciweb.urls'
WSGI_APPLICATION = 'ciweb.wsgi.application'

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'ciweb' / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
        'ciweb.accounts.context.pending',
        'ciweb.runs.context.site',
    ]},
}]

DB_URL = required('CI_UI_DB_URL', 'sqlite://')
DB_SCHEMA = required('CI_UI_DB_SCHEMA', may_be_empty = True)     # empty: the database's own default schema
_default_db = database_from_url(DB_URL, DB_SCHEMA)
if _default_db is None:
    raise ImproperlyConfigured('CI_UI_DB_URL is not an address of a database that the website can use')
if not TESTING:
    _default_db.setdefault('CONN_MAX_AGE', 60)
    _default_db.setdefault('CONN_HEALTH_CHECKS', True)
DATABASES = {'default': _default_db}
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'accounts.User'
AUTHENTICATION_BACKENDS = ['ciweb.accounts.backends.CIBackend']
PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.Argon2PasswordHasher',
    'django.contrib.auth.hashers.PBKDF2PasswordHasher',
]
if TESTING:
    PASSWORD_HASHERS = ['ciweb.accounts.testing.FastArgon2PasswordHasher']
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'ciweb.accounts.validators.ContainsUserDetailsValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 10}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]
LOGIN_URL           = 'login'
LOGIN_REDIRECT_URL  = '/'
LOGOUT_REDIRECT_URL = '/'
PASSWORD_RESET_TIMEOUT = 3600

_secure_cookies = required('CI_UI_SECURE_COOKIES', '0') == '1'
SESSION_COOKIE_AGE      = 12 * 3600
SESSION_COOKIE_SECURE   = _secure_cookies
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SECURE      = _secure_cookies
CSRF_COOKIE_SAMESITE    = 'Lax'
SECURE_REFERRER_POLICY  = 'same-origin'
SECURE_CONTENT_TYPE_NOSNIFF = True
if required('CI_UI_BEHIND_PROXY', '0') == '1':
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_HSTS_SECONDS = int(required('CI_UI_HSTS_SECONDS', '0'))
SECURE_SSL_REDIRECT = required('CI_UI_SSL_REDIRECT', '0') == '1'
X_FRAME_OPTIONS = 'DENY'

USE_TZ    = True
TIME_ZONE = required('TZ', 'UTC')
USE_I18N  = False

STATIC_URL  = '/static/'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    # every static address carries the time of the last change, so a changed style sheet or script is fetched again
    'staticfiles': {'BACKEND': 'ciweb.staticstorage.VersionedStaticFilesStorage'},
}
STATIC_ROOT = BASE_DIR / 'staticfiles'
# Serve the collected files (python manage.py collectstatic, done by bin/run-ui). While developing, or when that folder
# does not exist, read the files from the apps instead so that the pages never lose their style sheet.
WHITENOISE_USE_FINDERS = DEBUG or not STATIC_ROOT.exists()

LOG_LEVEL = required('CI_UI_LOG_LEVEL', 'INFO').upper()
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {'plain': {'format': '%(asctime)s %(levelname)s %(name)s: %(message)s'}},
    'handlers': {'console': {'class': 'logging.StreamHandler', 'formatter': 'plain'}},
    'loggers': {
        'django': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        'django.request': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        'django.security': {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        'ciweb': {'handlers': ['console'], 'level': LOG_LEVEL, 'propagate': False},
    },
}

CSRF_FAILURE_VIEW = 'ciweb.runs.views.csrf_failed'

MESSAGE_TAGS = {message_levels.SUCCESS: 'ok'}

# Outgoing email: the lines must be in the settings file; with an empty host or sender nothing is emailed.
EMAIL_HOST          = required('CI_SMTP_HOST', may_be_empty = True)
EMAIL_PORT          = int(required('CI_SMTP_PORT', '587'))
EMAIL_HOST_USER     = required('CI_SMTP_USER', may_be_empty = True)
EMAIL_HOST_PASSWORD = required('CI_SMTP_PASSWORD', may_be_empty = True)
_security           = required('CI_SMTP_SECURITY', 'starttls').lower()
EMAIL_USE_TLS       = _security == 'starttls'
EMAIL_USE_SSL       = _security == 'ssl'
EMAIL_TIMEOUT       = 20
DEFAULT_FROM_EMAIL  = required('CI_SMTP_FROM', may_be_empty = True)
MAIL_CONFIGURED     = bool(EMAIL_HOST and DEFAULT_FROM_EMAIL and PUBLIC_URL)
EMAIL_BACKEND       = 'django.core.mail.backends.smtp.EmailBackend' if MAIL_CONFIGURED else 'django.core.mail.backends.dummy.EmailBackend'

SITE_NAME         = required('CI_UI_SITE_NAME', 'Indian Kanoon CI')
RESULTS_DIR       = os.path.expanduser(os.path.expandvars(required('CI_RESULTS_DIR', '~/ci-results')))
# The repo profiles are written here for the Buildbot master and the runners (hub/repos.py): always `profiles.json` inside
# CI_RESULTS_DIR. The unit tests do not write it.
PROFILES_FILE     = '' if TESTING else os.path.join(RESULTS_DIR, 'profiles.json')
WORKERS_DIR       = os.path.expanduser(os.path.expandvars(required('CI_WORKERS_DIR')))
AUTO_START_WORKERS = required('CI_AUTO_START_WORKERS', '1') != '0'        # start a repository's workers on this machine when it is saved, or when a person presses the button
AUTO_CREATE_WORKERS = required('CI_AUTO_CREATE_WORKERS', '1') != '0'      # make a repository's worker folders on this machine when it is saved
BUILDBOT_URL      = required('CI_BUILDBOT_URL')
BUILDBOT_USER     = required('CI_BUILDBOT_USER')
BUILDBOT_PASS     = required('CI_BUILDBOT_PASSWORD')     # the password of the same account the master creates from them
AUTO_NAME         = 'Auto'
