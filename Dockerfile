FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y libatomic1 && pip install --no-cache-dir flask werkzeug playwright && playwright install --with-deps chromium
COPY server_cloud.py /app/server.py
EXPOSE 10000
CMD ["python", "server.py"]
