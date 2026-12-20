#!/bin/sh
set -e

echo "[SkyWolf HORECA Relay] Running database migrations..."
python manage.py migrate --noinput

echo "[SkyWolf HORECA Relay] Collecting static files..."
python manage.py collectstatic --noinput

if [ -n "$DJANGO_ADMIN_USERNAME" ] && [ -n "$DJANGO_ADMIN_PASSWORD" ]; then
  echo "[SkyWolf HORECA Relay] Ensuring admin superuser exists..."
  python manage.py shell -c "
import os
from django.contrib.auth import get_user_model
User = get_user_model()
u = os.environ['DJANGO_ADMIN_USERNAME']
p = os.environ['DJANGO_ADMIN_PASSWORD']
e = os.environ.get('DJANGO_ADMIN_EMAIL', 'admin@skywolfecosystem.com')
if not User.objects.filter(username=u).exists():
    User.objects.create_superuser(username=u, email=e, password=p)
    print(f'[SkyWolf HORECA Relay] Created superuser: {u}')
"
fi

echo "[SkyWolf HORECA Relay] Starting Daphne ASGI server on 0.0.0.0:8000..."
exec daphne -b 0.0.0.0 -p 8000 --proxy-headers config.asgi:application
