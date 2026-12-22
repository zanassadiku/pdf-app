# Pinned to the 3.12 minor on bookworm (security patch releases of 3.12.x are picked up on rebuild;
# bookworm is what provides ffmpeg 5.1 / LibreOffice 7.4). Never :latest.
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/srv \
    CONVERTER_DATA_DIR=/data \
    HOME=/home/app

# Bookworm ships ffmpeg 5.1 (needed for -fps_mode) and pandoc 2.17 (needed for --sandbox).
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg pandoc poppler-utils librsvg2-bin \
        libreoffice-writer libreoffice-calc \
        ghostscript tesseract-ocr tesseract-ocr-eng tesseract-ocr-deu tesseract-ocr-fra \
        tesseract-ocr-spa tesseract-ocr-ita tesseract-ocr-por tesseract-ocr-nld \
        fonts-dejavu fonts-liberation tini \
    && rm -rf /var/lib/apt/lists/* \
    && pandoc --version | head -1 && ffmpeg -version | head -1 \
    && gs --version && tesseract --version | head -1

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

RUN useradd --create-home --uid 10001 app && mkdir /data /spool /accounts /stats && chown app /data /spool /accounts /stats
USER app

ENTRYPOINT ["tini", "--"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]


FROM runtime AS test
USER root
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY tests ./tests
USER app
CMD ["pytest", "-v", "-ra", "-p", "no:cacheprovider"]
