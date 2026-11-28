FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# System packages:
#  - ffmpeg: video/audio rendering
#  - fonts-noto-*: caption text in Latin, Indic, Arabic, CJK and more scripts
#  - libfribidi0: lets Pillow shape complex scripts (Indic, Arabic) correctly
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        fonts-noto-core \
        fonts-noto-cjk \
        fonts-dejavu-core \
        libfribidi0 \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Optional extra trusted certificates (antivirus HTTPS scanning or a company
# proxy). See certs/README.md. With no *.crt files this changes nothing.
COPY certs/ /tmp/certs/
RUN find /tmp/certs -name '*.crt' -exec cp {} /usr/local/share/ca-certificates/ \; \
    && update-ca-certificates \
    && rm -rf /tmp/certs
# Make pip, Python's ssl module and HTTP clients use the system trust store.
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN sed -i 's/\r$//' /app/entrypoint.sh \
    && chmod +x /app/entrypoint.sh \
    && useradd --create-home --uid 1000 app \
    && mkdir -p /app/media /app/staticfiles \
    && chown -R app:app /app

USER app

EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["gunicorn", "contentgen.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "600"]
