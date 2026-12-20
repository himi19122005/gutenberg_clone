# API and background worker image. Everything here is free and runs locally: no paid AI or OCR.
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_THREAD_LIMIT=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-eng tesseract-ocr-fra tesseract-ocr-deu \
      poppler-utils hunspell-en-us hunspell-en-gb hunspell-tools default-jre-headless curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
# Tesseract "best" (most accurate LSTM) models for the languages we ship; the distro package
# only has the "fast" ones. Add more languages here if you digitise other scripts.
RUN mkdir -p /opt/tessdata_best && for l in eng fra deu osd; do \
      curl -fsSL -o /opt/tessdata_best/$l.traineddata https://github.com/tesseract-ocr/tessdata_best/raw/main/$l.traineddata; \
    done
WORKDIR /app
COPY backend/requirements.txt .
# rapidocr pulls in the desktop build of OpenCV, which needs X11/GL libraries a server doesn't
# have; both builds share the cv2 folder, so remove both and put the headless one back.
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y opencv-python opencv-python-headless \
    && pip install --no-cache-dir --no-deps opencv-python-headless==5.1.0.95
COPY backend/ .
COPY deploy/local-start.sh /usr/local/bin/local-start
# strip Windows line endings in case the file was checked out on Windows
RUN sed -i "s/\r$//" /usr/local/bin/local-start && chmod +x /usr/local/bin/local-start
ENV PGR_DATA_DIR=/data/pgr PGR_TESSDATA_BEST=/opt/tessdata_best
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4", "--proxy-headers"]
