# API and background worker image. Everything here is free and runs locally: no paid AI or OCR.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_THREAD_LIMIT=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-eng tesseract-ocr-fra tesseract-ocr-deu \
      poppler-utils hunspell-en-us hunspell-en-gb hunspell-tools default-jre-headless git curl \
    && rm -rf /var/lib/apt/lists/*
# Tesseract "best" (most accurate LSTM) models; the distro package ships the "fast" ones.
RUN git clone --depth 1 https://github.com/tesseract-ocr/tessdata_best /opt/tessdata_best \
    && rm -rf /opt/tessdata_best/.git
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ .
ENV PGR_DATA_DIR=/data/pgr PGR_TESSDATA_BEST=/opt/tessdata_best
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4", "--proxy-headers"]
