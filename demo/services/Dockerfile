# One Dockerfile for all four demo services; SERVICE picks the folder.
FROM python:3.12-slim
ARG SERVICE
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY common ./common
COPY ${SERVICE} ./svc
ENV PYTHONUNBUFFERED=1 SERVICE_NAME=${SERVICE}
CMD ["uvicorn", "svc.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
