# fico-food
유통 회사 사장 아빠가 장부 이미지 엑셀로 바꾸게 클로드 계정 달라고 해서 그냥 내가 사이트 만들어줌

## 무엇을 하나
장부 사진이나 화면 캡처(PNG/JPG)를 올리면 Claude가 표를 읽어 엑셀 파일로 만들어 줍니다.
- 읽은 표는 화면에서 바로 고칠 수 있습니다.
- 수량×단가=금액, 세액=금액의 10%, 품목 합계=거래금액, 앞 줄 잔액과의 연결을 자동 검산해서 틀린 줄을 빨갛게 표시합니다.
- 올린 이미지는 서버에 저장하지 않습니다. (서버 로그에는 줄 수와 토큰 수만 남습니다.)

```
브라우저(static/) ──이미지+접속 코드──▶ FastAPI(app/main.py) ──▶ Claude API(app/extract.py)
   ▲  검산(verify.js)·엑셀 생성(xlsx.js)은 브라우저에서 실행
```

## 폴더
| 경로 | 내용 |
|---|---|
| `app/main.py` | 서버. 접속 코드, IP별 분당 한도, 하루 전체 한도, 코드 무차별 대입 차단 |
| `app/extract.py` | 이미지 준비와 Claude 호출 (API 호출은 이 파일에만 있음) |
| `static/` | 화면(`index.html`), 검산(`verify.js`), 엑셀 생성(`xlsx.js`), 가상 샘플 데이터 |
| `tests/` | pytest (서버·검산·엑셀 생성) |
| `scripts/` | 샘플 데이터 생성, 브라우저 스모크 테스트 |
| `docs/DEPLOY.md` | 배포 방법 (Render) |
| `docs/CLAUDE_CODE_PROMPT.md` | Claude Code에 붙여 넣는 작업 프롬프트 |

## 로컬 실행
```bash
pip install -r requirements-dev.txt
cp .env.example .env          # 값을 채운다
set -a; source .env; set +a
uvicorn app.main:app --reload --port 8000
# http://localhost:8000
pytest                         # 테스트
```

## 환경변수
| 이름 | 설명 | 기본값 |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude API 키 (필수) | |
| `APP_PASSWORD` | 접속 코드 (필수. 없으면 서버가 변환을 거부함) | |
| `MODEL` | 사용할 모델 | `claude-sonnet-5-5` |
| `DAILY_LIMIT` | 하루 최대 변환 쪽 수 (한국 시간 기준) | 20 |
| `RATE_PER_MIN` | IP당 분당 최대 요청 | 6 |
| `GLOBAL_RATE_PER_MIN` | 전체 분당 최대 요청 (IP 위조 대비) | 20 |

## 비용
`python scripts/cost_check.py`로 가상 장부 이미지(실제 장부 캡처와 같은 크기, 한 쪽 28~30줄) 기준 비용을 계산합니다. Sonnet 5.5(입력 100만 토큰당 $2, 출력 $10) 기준 **한 장에 약 $0.018~0.027(25~38원, 1달러=1,400원 가정)**입니다. 이미지 토큰은 공식 계산식(가로×세로÷750)으로, 글자 토큰은 범위로 어림한 값입니다.
- 정확한 값: `ANTHROPIC_API_KEY=... python scripts/cost_check.py --real 사진.png` (변환 1회 비용 발생)
- 운영 중에는 서버 로그(Render의 Logs)에 변환마다 `in=`, `out=` 토큰 수와 `cost=$0.0xxx (약 NN원)`, 오늘 사용량 `today=3/20`이 찍힙니다.
- `DAILY_LIMIT`(기본 20장)이 하루 비용의 상한입니다. 20장을 다 써도 약 $0.55(800원 안팎)입니다.

## 보안
- 접속 코드는 상수 시간 비교, 10분에 IP당 8회·전체 30회 틀리면 잠시 잠금.
- 접속 코드와 본문 크기를 확인한 **뒤에** 업로드를 읽음. 파일 1개, 10MB, 4,000만 화소 이하, 실제 형식이 PNG/JPG/WebP인 것만 처리.
- IP는 프록시 헤더에서 오므로 위조될 수 있어, IP별 한도는 보조이고 전체 한도(분당·하루·틀린 횟수)가 실제 상한.
- 보안 헤더(CSP로 외부 스크립트·인라인 스크립트 차단, 프레임 삽입 금지 등). API 문서 화면은 꺼 둠.
- API 키·접속 코드는 환경변수에만. Anthropic 콘솔의 월 사용 한도도 함께 걸어 두는 것을 권장.

## 주의
- 이 레포는 public일 수 있으므로 실제 장부 이미지·엑셀·API 키·접속 코드를 절대 커밋하지 않습니다. (`.gitignore`에 이미지와 엑셀을 막아 두었습니다.)
- 접속 코드와 한도는 메모리에 저장되어, 서버가 재시작되면 초기화됩니다. 서버를 여러 대로 늘리면 한도가 서버별로 따로 계산됩니다.
