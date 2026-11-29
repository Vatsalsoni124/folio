FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install --no-install-recommends -y tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --home-dir /app folio \
    && mkdir /app/.folio && chown folio /app/.folio
COPY requirements.txt requirements-semantic.txt ./
ARG ENABLE_SEMANTIC=0
RUN if [ "$ENABLE_SEMANTIC" = "1" ]; then pip install --no-cache-dir -r requirements-semantic.txt; \
    else pip install --no-cache-dir -r requirements.txt; fi
COPY folio ./folio
USER folio
EXPOSE 8000
CMD ["uvicorn", "folio.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
