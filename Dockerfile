FROM ://microsoft.com
WORKDIR /app
RUN pip install --no-cache-dir flask werkzeug
COPY server_cloud.py /app/server.py
EXPOSE 10000
CMD ["python", "server.py"]
