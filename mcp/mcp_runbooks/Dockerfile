FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
RUN python -m pip install --no-cache-dir fastapi uvicorn
COPY mcp/common ./mcp/common
COPY mcp/mcp_runbooks/server.py ./server.py
COPY mcp/mcp_runbooks/runbooks ./runbooks
EXPOSE 9104
HEALTHCHECK --interval=10s --timeout=5s --retries=5 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:9104/healthz', timeout=3)" || exit 1
CMD ["python", "-m", "uvicorn", "server:app", "--host", "0.0.0.0", "--port", "9104"]
