FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg util-linux && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY *.py client.js longpress.js host.js alarm-host.js memory-host.js intercom-host.js report.html wallpanel/
COPY admin/ wallpanel/admin/
COPY example/ wallpanel/example/
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9128/health',timeout=3)"
CMD ["python", "-m", "wallpanel.server"]
