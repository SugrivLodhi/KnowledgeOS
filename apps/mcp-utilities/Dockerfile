FROM python:3.12-slim
RUN useradd --create-home app
WORKDIR /app
RUN pip install --no-cache-dir "mcp>=2.4.1" "uvicorn>=0.30" tzdata
COPY server.py .
USER app
EXPOSE 8765
CMD ["python", "server.py"]
