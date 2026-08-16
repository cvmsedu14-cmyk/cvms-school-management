FROM python:3.13-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

ENV PYTHONUNBUFFERED=1
ENV CVMS_DATABASE=/var/data/cvms.sqlite3
EXPOSE 8000
CMD ["/bin/sh", "-c", "python -c 'from cvms.web import initialize; initialize()' && exec gunicorn --workers 2 --threads 4 --bind 0.0.0.0:${PORT:-8000} cvms.web:app"]
