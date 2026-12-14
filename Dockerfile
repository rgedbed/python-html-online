
FROM python:3.11-slim

WORKDIR /app

COPY . .

RUN pip install --no-cache-dir fastapi uvicorn python-multipart flask

CMD ["sh", "-c", "uvicorn main:asgi_app --host 0.0.0.0 --port ${PORT:-10000}"]
