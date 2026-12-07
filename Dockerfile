# ImageSorter on a NAS: the index and search run here; you use it in a browser.
# docker compose up -d   (see docker-compose.yml and docs/NAS.md)
FROM python:3.12-slim-bookworm

# FFmpeg makes video previews and reads sound; ExifTool reads dates, places and cameras.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libimage-exiftool-perl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir . && rm -rf /root/.cache

ENV IMAGESORTER_DATA=/data \
    IMAGESORTER_FOLDERS=/photos \
    IMAGESORTER_PORT=8642 \
    PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8642
HEALTHCHECK --interval=60s --timeout=10s --start-period=30s \
  CMD python -c "import urllib.request,os; urllib.request.urlopen('http://127.0.0.1:%s/api/server' % os.environ['IMAGESORTER_PORT'], timeout=5)"
LABEL org.opencontainers.image.title="ImageSorter" \
      org.opencontainers.image.description="Local, private search for your own photos and videos" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"
CMD ["imagesorter-server"]
