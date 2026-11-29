FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=3000 DATA_DIR=/app/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py ./
COPY trainer ./trainer
COPY content ./content
COPY assets/certs ./assets/certs
COPY assets/library ./assets/library
COPY web ./web
RUN mkdir -p /app/data
EXPOSE 3000
CMD ["python", "app.py"]
