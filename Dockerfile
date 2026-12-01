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
# Render 등은 PORT 환경변수를 넣어 준다. 접속자 IP 는 app/main.py 의 _client_ip 가 프록시 헤더에서 직접 고른다
# (uvicorn 의 proxy-headers 는 X-Forwarded-For 맨 앞의 위조 가능한 값을 쓰므로 켜지 않는다).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --no-server-header"]
