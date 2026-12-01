# 배포와 운영 (Render)

`Dockerfile`과 `render.yaml`이 준비되어 있습니다. Render 계정 로그인과 키 입력만 직접 하면 됩니다.

## 준비물
1. **Anthropic API 키**: console.anthropic.com 에서 만들고 크레딧을 충전합니다. 같은 화면에서 **월 사용 한도**를 꼭 걸어 두세요. (Claude 구독과 API 요금은 따로입니다.)
2. **접속 코드**: 사용자에게 알려 줄 문자열입니다. 12자 이상, 추측하기 어렵게 정하세요. (예: 단어 4개를 이은 것)

## 처음 배포하기
### 방법 1. Web Service로 직접 만들기 (권장)
1. render.com 가입 → GitHub 연결 → 이 레포 접근 허용.
2. **New + → Web Service** → `fico-food` 레포 선택.
3. Runtime은 **Docker**, Plan은 **Free**를 고릅니다.
4. **Environment Variables**에 아래 두 개를 넣습니다. 나머지는 코드에 기본값이 있어 넣지 않아도 됩니다.
   - `ANTHROPIC_API_KEY` = 콘솔에서 만든 키
   - `APP_PASSWORD` = 접속 코드
5. **Create Web Service** → 배포가 끝나면 `https://<이름>.onrender.com` 주소가 생깁니다.

### 방법 2. Blueprint
**New + → Blueprint** → 레포 선택 → Apply. 이 방법은 만들 때 키 입력 칸이 안 나올 수 있습니다. 그때는 만들어진 서비스의 **Environment** 메뉴에서 위 두 값을 넣고 Save 하면 다시 배포됩니다.

### 확인
- 주소 뒤에 `/healthz`를 붙여 `{"ok":true}`가 나오면 서버는 정상입니다.
- 사이트에서 접속 코드를 넣고 「저장」 → 저장됐다는 표시가 나오면 코드 설정도 정상입니다.
- 장부 사진 **1장**으로 변환해 보고, Logs 탭에 `transcribe ok … cost=$…` 줄이 찍히는지 봅니다.

## 환경변수
| 이름 | 뜻 | 기본값 |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude API 키 (필수, 없으면 변환 거부) | |
| `APP_PASSWORD` | 접속 코드 (필수, 없으면 변환 거부) | |
| `MODEL` | 사용할 모델 | `claude-sonnet-5-5` |
| `DAILY_LIMIT` | 하루 최대 변환 장수 (한국 시간 기준, 비용 상한) | 20 |
| `PRECHECK` / `PRECHECK_MODEL` | 장부가 아닌 사진을 싼 모델로 먼저 걸러 냅니다. `PRECHECK=off` 로 끕니다 | 켜짐 / `claude-haiku-5-5` |
| `RATE_PER_MIN` | 접속자(IP)당 분당 최대 요청 | 6 |
| `GLOBAL_RATE_PER_MIN` | 전체 분당 최대 요청 | 20 |
| `PRICE_IN`, `PRICE_OUT`, `KRW_PER_USD` | 로그에 찍는 비용 계산용 (100만 토큰당 달러, 환율) | 2, 10, 1400 |

## 운영
- **사용량·비용 보기**: Logs 탭에서 `transcribe ok`를 검색하면 변환마다 `rows=줄 수 in=입력토큰 out=출력토큰 cost=$… (약 …원) today=오늘사용/한도`가 보입니다.
- **접속 코드 바꾸기**: Environment에서 `APP_PASSWORD`를 바꾸고 Save → 다시 배포됩니다. 사용자 화면에서 「코드 바꾸기」를 눌러 새 코드를 넣으면 됩니다.
- **한도 바꾸기**: Environment에 `DAILY_LIMIT`를 넣거나 고칩니다. (Render에 적은 값이 코드 기본값보다 우선합니다.)
- **코드 수정 반영**: `main` 브랜치에 푸시하면 자동으로 다시 배포됩니다.

## 무료 플랜 특성
- 15분 동안 접속이 없으면 잠들고, 다음 접속 때 깨어나는 데 약 1분 걸립니다. 불편하면 유료 플랜(월 $7부터)으로 올리면 됩니다.
- 하루 사용량과 틀린 코드 횟수는 메모리에 있어서, 잠들었다 깨면 초기화됩니다. 그래서 Anthropic 콘솔의 **월 사용 한도**를 꼭 함께 거세요.

## 오류가 났을 때
화면에는 원인 대신 **오류 번호**(예: `3FA91C`)만 나옵니다. Logs 탭에서 그 번호를 검색하면 원인이 적힌 줄이 나옵니다.

```
anthropic_error ref=3FA91C status=404 type=not_found_error request_id=req_... model=claude-sonnet-5-5 msg=model: ...
```

| 로그의 `status` / `type` | 뜻 | 할 일 |
|---|---|---|
| 401 `authentication_error` | API 키가 틀림 | `ANTHROPIC_API_KEY`를 다시 붙여 넣기 (앞뒤 공백 주의) |
| 400 + msg에 `credit balance` | 크레딧 부족 | 콘솔에서 충전 |
| 403 `permission_error` | 이 키로 그 모델을 쓸 수 없음 | 콘솔에서 키 권한 확인, 또는 `MODEL` 변경 |
| 404 `not_found_error` | 모델 이름이 틀림 | `MODEL` 값 확인 (지우면 기본값) |
| 400 `invalid_request_error` (그 밖) | 요청 형식 문제 | msg 내용을 개발자에게 전달 |
| 429 / 500 / 529 | 일시적인 혼잡 | 잠시 뒤 다시 시도 |
| `transcribe unexpected` | 서버 코드 오류 | 그 아래 줄을 개발자에게 전달 |

- 화면에 "서버에 접속 코드가 설정되지 않았습니다": `APP_PASSWORD`가 비어 있습니다.
- 로그에는 API 키, 접속 코드, 사진 내용이 남지 않습니다.
- 비용이 나가지 않은 실패는 하루 사용량에서 빼 줍니다.
