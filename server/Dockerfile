# Hugging Face Space (Docker SDK) or any container host. Build from the repository root:  docker build -f server/Dockerfile .
FROM python:3.11-slim
RUN useradd -m -u 1000 user
WORKDIR /app
COPY server/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY saddlebench /app/saddlebench
COPY server/app.py /app/app.py
COPY site/downloads/saddlebench20_minima.zip /app/minima.zip
USER user
ENV PYTHONUNBUFFERED=1 OMP_NUM_THREADS=1 SB_MAX_TOTAL_MB=60 SB_MAX_FILE_MB=30 SB_MAX_SECONDS=300
EXPOSE 7860
CMD ["sh", "-c", "exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]
