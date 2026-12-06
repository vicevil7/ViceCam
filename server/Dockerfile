FROM python:3.12-slim
WORKDIR /app
COPY server.py nvr.py tapo.py site_config.py /app/
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
CMD ["python", "server.py"]
