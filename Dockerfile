FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN DJANGO_SECRET_KEY=build-only python manage.py collectstatic --noinput
RUN useradd --create-home app
USER app
EXPOSE 8000
# Without Redis keep WEB_CONCURRENCY=1 so rate-limit counters stay accurate.
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py flushexpiredtokens && python manage.py clearsessions && gunicorn config.wsgi --bind 0.0.0.0:${PORT:-8000} --workers ${WEB_CONCURRENCY:-1} --threads 4 --access-logfile -"]
