# ImageSorter on a NAS: the index and search run here; you use it in a browser.
# docker compose up -d   (see docker-compose.yml and docs/NAS.md)
FROM python:3.12-slim-bookworm

# FFmpeg makes video previews and reads sound; ExifTool reads dates, places and cameras.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libimage-exiftool-perl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# The exact package versions of uv.lock (the ones the tests ran with), checked by their hashes.
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir uv==0.11.32 \
 && uv export --locked --no-dev --no-emit-project -o /tmp/requirements.txt \
 && pip uninstall -y uv \
 && pip install --no-cache-dir -r /tmp/requirements.txt \
 && pip install --no-cache-dir --no-deps . \
 && rm -rf /root/.cache /tmp/requirements.txt
COPY packaging/THIRD-PARTY-NOTICES.txt ./
COPY packaging/licenses ./licenses
# Runs ImageSorter as the owner of the photos (or PUID/PGID), not as root: see the script.
COPY packaging/docker-entrypoint.sh /usr/local/bin/imagesorter-entrypoint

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
      org.opencontainers.image.licenses="GPL-3.0-or-later" \
      org.opencontainers.image.authors="patschgo" \
      org.opencontainers.image.vendor="patschgo" \
      org.opencontainers.image.source="https://github.com/patschgoo/ImageSorter"
ENTRYPOINT ["imagesorter-entrypoint"]
CMD ["imagesorter-server"]
