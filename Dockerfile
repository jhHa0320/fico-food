FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app ./app
COPY static ./static
RUN useradd -m appuser
USER appuser
EXPOSE 10000
# Render 등은 PORT 환경변수를 넣어 준다. 프록시 뒤에서 실제 접속자 IP 를 쓰도록 proxy-headers 를 켠다.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --forwarded-allow-ips='*'"]
