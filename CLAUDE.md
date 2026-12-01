# fico-food

장부 이미지(PNG/JPG)를 올리면 Claude API로 표를 읽어 검산하고 엑셀로 내려받는 웹앱. 사용자는 컴퓨터에 익숙하지 않은 50대 중반 비개발자 한 명이며, 서버 비용은 운영자의 API 키에서 나간다.

## 구조
- `app/main.py`: FastAPI. `/api/check-code`(코드만 확인, 비용 없음), `/api/transcribe`(접속 코드, 분당·하루 한도, 무차별 대입 차단), `/healthz`, `static/` 서비스, 보안 헤더(CSP).
- `app/extract.py`: 이미지 준비(Pillow), 사전 검사(싼 모델로 거래처 내역 사진인지 먼저 확인), Claude 호출(tool_use 로 JSON 강제), 결과 정리. **Anthropic 호출은 이 파일에만 둔다.**
- `static/`: 의존성 없는 순수 JS. `index.html`(입력 화면 → 결과 화면), `app.css`, `app.js`, `verify.js`(자동 검산), `xlsx.js`(엑셀 직접 생성, zip store 방식). 테스트용 가상 데이터는 `tests/fixtures/demo_*.json`.
- 행 스키마(전 구간 공통): `date, gubun, account, desc, qty, price, amount, tax, txn, paid, balance` (없으면 null).
  - 행에 맞는 키가 없는 인쇄 열은 `extra: {열 이름: 값}`.
- `/api/transcribe` 응답: `{rows, meta:{title, header_lines, columns:[{label,key}], footer_rows}}` (모델 이름·토큰은 로그에만).
  - 엑셀은 **사진과 같은 모양**으로 만든다: 사진의 제목, 머리 글줄, 인쇄된 열 이름과 순서, 합계 줄.
  - 사용자가 정한 엑셀 이름은 **파일 이름에만** 쓰고 엑셀 내용에는 넣지 않는다. 엑셀에 검산 칸을 넣지 않는다(검산은 화면의 빨간 줄로만).

## 명령
- 테스트: `pip install -r requirements-dev.txt && pytest` (node 가 있으면 검산·엑셀 테스트도 돈다)
- 브라우저 스모크: `CHROME_PATH=... python scripts/e2e_smoke.py` (Anthropic 호출은 가짜로 대체)
- 실행: `uvicorn app.main:app --reload`
- 샘플 데이터 재생성: `python scripts/make_demo.py`
- 가상 장부 이미지 만들기: `python scripts/make_sample_image.py [detail|summary]`
- 한 장 비용 계산: `python scripts/cost_check.py` (키 있으면 `--real 사진.png` 로 실측)

## 지켜야 할 것
- **이 레포는 public 일 수 있다.** 실제 장부 이미지, 엑셀, 거래 데이터, API 키, 접속 코드를 커밋하지 않는다. 테스트와 데모는 가상 데이터만 쓴다.
- 비용이 나가는 경로(`/api/transcribe`)의 인증·한도 검사는 모델 호출보다 먼저 한다. 설정(접속 코드, API 키)이 없으면 거부하는 쪽(fail closed)으로 둔다.
- 화면 문구는 한국어, 쉬운 말. 오류는 "무엇이 잘못됐고 어떻게 하면 되는지"를 쓴다. 글자와 버튼은 넉넉한 크기로, 한 화면에서 올리기 → 확인하기 → 저장하기 순서가 분명하게.
- 모델이 읽은 품목명(적요)은 틀릴 수 있다. 숫자는 검산으로 잡고, 이름은 사람이 화면에서 고친다는 전제로 설계한다. 모델 출력을 조용히 "고쳐서" 보여주지 않는다.
- 테스트는 실제 Anthropic API 를 절대 부르지 않는다(`tests/conftest.py` 의 `no_real_api` 가 막음). SDK 형식 검증은 `tests/test_sdk_contract.py` 처럼 HTTP 전송만 가짜로 바꾼다. anthropic SDK 2.x 는 `httpx2` 를 쓴다.
- 화면 스크립트는 `static/app.js`, 스타일은 `static/app.css` 에 둔다. CSP 가 인라인 스크립트·인라인 스타일(`style=""` 포함)을 막는다.
- 접속 코드는 화면에서 `encodeURIComponent` 로 보내고 서버가 `unquote` 한다(한글 코드 가능). localStorage 에는 서버 확인 뒤에만 저장한다.
- 접속자 IP 는 `main._client_ip` 만 쓴다 (Cloudflare 헤더 → X-Forwarded-For 맨 뒤). uvicorn `--proxy-headers` 는 위조 가능한 맨 앞 값을 쓰므로 켜지 않는다.
- 하루 한도: 모델을 부르기 전에 난 실패만 사용량을 돌려준다(`ExtractError(billed=False)`). 모델 호출 뒤의 실패·시간 초과·예상 못 한 오류는 돌려주지 않는다. 예외: 사전 검사가 "장부 아님"으로 걸러 본 변환을 하지 않은 경우(싼 검사 비용만 남음)는 돌려준다.
- 사전 검사(`extract.precheck`)는 확실히 "NO"일 때만 거른다. 오류·모호한 답은 그대로 본 변환을 진행한다(fail open). 걸러진 사진은 화면의 「그래도 읽기」(`X-Skip-Check: 1`)로 검사 없이 읽을 수 있다. 검사 비용은 본 모델 가격 환경변수(`PRICE_IN/OUT`)와 따로 계산한다.
- API 응답에는 `rows`, `meta` 만 보낸다. 모델 이름·토큰 수는 로그에만.
- 엑셀 저장은 사진을 모두 읽은 뒤에만 켜진다(「이 엑셀만」은 그 엑셀의 사진, 「모두 저장」은 전체). 잠긴 까닭은 저장 막대에 한 줄로 보여 준다.
- 화면의 숫자는 반올림해 보여 주지 않는다(입력 칸 글자가 바뀌지 않으면 값도 바꾸지 않는다). 「표 복사」는 `= + - @` 로 시작하는 글자 앞에 `'` 를 붙인다.
- 변경 후에는 `pytest`를 돌리고, 화면을 바꿨으면 `scripts/e2e_smoke.py`도 돌린다.
