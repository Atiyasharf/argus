FROM python:3.12-slim

WORKDIR /app

# tesseract-ocr is the actual OCR engine the .png connector needs at
# runtime (engine/connectors/file.py) - pytesseract, installed below via
# pip, only wraps this CLI binary, it doesn't ship an OCR engine itself.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY engine ./engine
COPY api ./api
COPY policies ./policies

RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
