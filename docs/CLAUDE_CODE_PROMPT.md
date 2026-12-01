# Claude Code로 이어서 개발하기

레포를 받은 폴더에서 `claude`를 실행하고 아래 "첫 프롬프트"를 붙여 넣으세요. `CLAUDE.md`(프로젝트 규칙)는 Claude Code가 자동으로 읽습니다.

## 준비
```bash
git clone https://github.com/jhHa0320/fico-food && cd fico-food
pip install -r requirements-dev.txt
cp .env.example .env        # ANTHROPIC_API_KEY, APP_PASSWORD 채우기
mkdir -p private            # 실제 장부 사진과 정답 JSON 은 여기에만 (gitignore 됨)
```

## 첫 프롬프트
```
이 레포(fico-food)는 장부 사진을 올리면 Claude API로 표를 읽어 검산하고, 사진과 같은 모양의 엑셀로 내려받는 웹앱이야.
사용자는 컴퓨터에 익숙하지 않은 50대 한 분이고, API 비용은 내 키에서 나가. Render 무료 플랜에 배포되어 있어.
먼저 CLAUDE.md, README.md, docs/DEPLOY.md, app/, static/, tests/ 를 읽고 구조를 파악해 줘.

지금 상태:
- 입력 화면(엑셀 수 → 엑셀마다 사진 상자) → 변환 → 결과 화면(표 수정, 빨간 줄 검산, 엑셀 저장).
- 엑셀은 사진의 제목, 머리 줄, 인쇄된 열 이름, 합계 줄을 그대로 따른다. 사용자가 정한 이름은 파일 이름에만 쓴다.
- pytest 와 scripts/e2e_smoke.py 는 Anthropic 호출을 가짜로 바꿔서 돈다. 실제 모델 호출은 운영 로그로만 확인한다.
- 알게 된 것: claude-sonnet-5-5 는 tool_choice 의 tool/any(도구 강제)를 지원하지 않아 400 이 난다. 그래서 auto + 지시문 + 글 JSON 대체 경로를 쓴다.
- 이전 비교(장부 1~2쪽): 숫자는 Haiku·Sonnet 모두 정확, 품목명은 Sonnet 이 더 정확(약 85% 대 60%).

반드시 지킬 것: CLAUDE.md 의 "지켜야 할 것" 전부. 특히 실제 장부·키·접속 코드 커밋 금지, 인증·한도 검사는 모델 호출보다 먼저,
화면에는 오류 번호만 보이고 원인은 정리된 로그에만, 테스트에서 실제 API 호출 금지.
변경할 때마다 pytest 를 돌리고, 화면을 바꾸면 scripts/e2e_smoke.py 도 돌려. 기능 단위로 브랜치를 따서 커밋해 줘.

할 일 (하나씩, 끝날 때마다 무엇을 바꿨고 어떻게 검증했는지 짧게 보고):
1. 정확도 측정: private/ 의 실제 사진과 정답 JSON 쌍으로 채점하는 scripts/eval.py (숫자 일치율, 적요 일치율, 제목·열 이름·합계 줄 일치, 검산 통과율, 장당 토큰·비용). 사진과 정답은 커밋 금지.
2. 품목명 교정 제안: 사용자가 고친 적요를 브라우저(localStorage)에 "품목 사전"으로 쌓고, 비슷한 이름이 나오면 "이렇게 고칠까요?" 제안만(자동 적용 금지). 내보내기·가져오기 버튼.
3. 쪽 순서 확인: 한 엑셀 안에서 앞 쪽 마지막 잔액과 다음 쪽 첫 잔액이 이어지지 않으면 "사진 순서를 확인해 주세요" 안내.
4. 걸린 쪽만 다시 읽기: 빨간 줄이 있는 사진에 「이 사진 다시 읽기」 버튼, FALLBACK_MODEL 환경변수, DAILY_LIMIT 에 포함.
5. 운영: 접속 코드가 필요한 /api/usage (오늘 사용 장수, 토큰, 추정 비용).

먼저 1번부터. 시작 전에 계획을 짧게 말해 줘.
```
