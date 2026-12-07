FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PSV_API_HOST=0.0.0.0 \
    PSV_AUTH_FILE=/data/auth.json

WORKDIR /app

COPY requirements.txt ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc g++ \
    && pip install --no-cache-dir --upgrade pip \
    && grep -viE '^(pyqt5|pytest|matplotlib)' requirements.txt > /tmp/req-server.txt \
    && pip install --no-cache-dir -r /tmp/req-server.txt \
    && rm -f /tmp/req-server.txt \
    && apt-get purge -y --auto-remove gcc g++ \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/sh appuser

COPY core/ ./core/
COPY api/ ./api/
COPY desktop/__init__.py desktop/auth.py ./desktop/
COPY vendor_data/ ./vendor_data/
COPY web_app.py ./

RUN mkdir -p /data && chown appuser:appuser /data && chmod 700 /data && chown -R appuser:appuser /app
USER appuser

EXPOSE 8501

HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health')" || exit 1

CMD ["streamlit", "run", "web_app.py", "--server.address=0.0.0.0", "--server.port=8501"]
