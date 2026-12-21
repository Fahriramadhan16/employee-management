FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 EMP_DB_PATH=/data/employee_management.db
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 sdm \
    && mkdir -p /data && chown sdm:sdm /data
COPY *.py style.css ./
COPY .streamlit/config.toml .streamlit/config.toml
USER sdm
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import urllib.request as r; r.urlopen('http://127.0.0.1:8501/_stcore/health',timeout=4)"
CMD ["python","-m","streamlit","run","employee_management.py","--server.address=0.0.0.0","--server.port=8501"]
