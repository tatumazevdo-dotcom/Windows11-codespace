FROM python:3.12-slim
RUN pip install --no-cache-dir "aiohttp>=3.9,<4"
WORKDIR /app
COPY proxy.py pad.js ./
ENV PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["python", "/app/proxy.py"]
