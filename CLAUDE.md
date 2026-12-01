# fico-food

장부 이미지(PNG/JPG)를 올리면 Claude API로 표를 읽어 검산하고 엑셀로 내려받는 웹앱. 사용자는 컴퓨터에 익숙하지 않은 50대 중반 비개발자 한 명이며, 서버 비용은 운영자의 API 키에서 나간다.

## 구조
- `app/main.py`: FastAPI. `/api/transcribe`(접속 코드, 분당 한도, 하루 한도, 무차별 대입 차단), `/healthz`, `static/` 서비스.
- `app/extract.py`: 이미지 준비(Pillow), Claude 호출(tool_use 로 JSON 강제), 결과 정리. **Anthropic 호출은 이 파일에만 둔다.**
- `static/`: 의존성 없는 순수 JS. `index.html`(화면), `verify.js`(자동 검산), `xlsx.js`(엑셀 직접 생성, zip store 방식), `demo_*.json`(가상 샘플).
- 행 스키마(전 구간 공통): `date, gubun, account, desc, qty, price, amount, tax, txn, paid, balance` (없으면 null).
  - 행에 맞는 키가 없는 인쇄 열은 `extra: {열 이름: 값}`.
- `/api/transcribe` 응답: `{rows, meta:{title, header_lines, columns:[{label,key}], footer_rows}, usage, model}`.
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
- 화면 스크립트는 `static/app.js` 에 둔다. CSP 가 인라인 스크립트를 막는다.
- 변경 후에는 `pytest`를 돌리고, 화면을 바꿨으면 `scripts/e2e_smoke.py`도 돌린다.
