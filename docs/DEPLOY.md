# 배포 (Render)

`render.yaml`과 `Dockerfile`이 준비되어 있어서 Render에서 레포만 연결하면 됩니다. 로그인과 키 입력은 본인이 직접 해야 합니다.

## 준비물 두 가지
1. **Anthropic API 키**: console.anthropic.com 에서 API 키를 만들고 크레딧을 충전합니다. 같은 콘솔에서 월 사용 한도를 걸어 두세요. (Claude 구독과 API는 별도 결제입니다.)
2. **접속 코드**: 아버님께 알려 줄 문자열입니다. 길고 추측하기 어렵게 정하세요. (예: 단어 4개 이상)

## 순서
1. render.com 가입 후 GitHub 계정을 연결하고 이 레포(`fico-food`)에 접근을 허용합니다.
2. Dashboard에서 **New + → Blueprint**를 눌러 이 레포를 고릅니다. `render.yaml`을 읽어 `fico-food` 서비스가 제안됩니다.
3. 환경변수 입력 칸이 나오면 `ANTHROPIC_API_KEY`와 `APP_PASSWORD`를 직접 입력합니다. (`MODEL`, `DAILY_LIMIT`, `RATE_PER_MIN`은 이미 채워져 있습니다.)
4. **Apply**를 누르면 빌드와 배포가 시작됩니다. 끝나면 `https://<서비스이름>.onrender.com` 주소가 생깁니다.
5. 주소 뒤에 `/healthz`를 붙여 `{"ok":true}`가 나오는지 확인합니다.
6. 아버님께 **주소와 접속 코드**를 알려 드립니다. 처음 접속해 코드를 입력하면 그 컴퓨터에 기억됩니다.

## 무료 플랜 동작
- 15분 동안 접속이 없으면 서비스가 잠들고, 다음 접속 때 다시 깨어나는 데 약 1분 걸립니다. 매번 느리면 유료 플랜(월 $7부터)으로 올리면 됩니다.
- 한도 기록(하루 사용량, 틀린 코드 횟수)은 메모리에 있어서 잠들었다 깨면 초기화됩니다. 비용 상한이 필요하면 Anthropic 콘솔의 월 사용 한도를 함께 쓰세요.

## 이후 수정
`main` 브랜치에 푸시하면 자동으로 다시 배포됩니다(`autoDeploy: true`).

## 잘 안 될 때
화면에는 원인 대신 **오류 번호**(예: `3FA91C`)만 나옵니다. Render의 **Logs** 탭 검색창에 그 번호를 넣으면 원인이 적힌 줄이 나옵니다.

```
anthropic_error ref=3FA91C status=404 type=not_found_error request_id=req_... model=claude-sonnet-5-5 msg=model: ...
```

| 로그의 `status` / `type` | 뜻 | 할 일 |
|---|---|---|
| 401 `authentication_error` | API 키가 틀림 | Render Environment의 `ANTHROPIC_API_KEY`를 다시 붙여 넣기 (앞뒤 공백 주의) |
| 400 + msg에 `credit balance` | 크레딧 부족 | console.anthropic.com 에서 충전 |
| 403 `permission_error` | 이 키로 그 모델을 쓸 수 없음 | 콘솔에서 키 권한 확인, 또는 `MODEL` 변경 |
| 404 `not_found_error` | 모델 이름이 틀림 | Render Environment의 `MODEL` 값 확인 (비우면 기본값) |
| 400 `invalid_request_error` (그 밖) | 요청 형식 문제 | msg 내용을 개발자에게 전달 |
| 429 / 500 / 529 | 일시적인 혼잡 | 잠시 뒤 다시 시도 |
| `transcribe unexpected` | 서버 코드 오류 | 그 아래 줄의 오류 내용을 개발자에게 전달 |

- 화면에 "서버에 접속 코드가 설정되지 않았습니다": `APP_PASSWORD`가 비어 있습니다.
- 로그에는 API 키·접속 코드·사진 내용이 남지 않습니다. API 키처럼 생긴 글자는 앞부분만 남기고 가립니다.
- 비용이 나가지 않은 실패는 하루 사용량에서 빼 줍니다. 서버 오류가 2번 연달아 나면 화면이 나머지 사진을 보내지 않고 멈춥니다.
