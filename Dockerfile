FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    API_HOST=0.0.0.0 \
    API_PORT=8000 \
    API_RELOAD=False

WORKDIR /app

# PyTorch with CUDA 12.8. The wheel bundles the CUDA runtime, so the host only
# needs a recent NVIDIA driver. Installed first so this large layer is cached.
RUN pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Models, logs and uploads are mounted as volumes (see docker-compose.yml).
RUN mkdir -p models logs uploads

EXPOSE 8000

CMD ["python", "main.py"]
