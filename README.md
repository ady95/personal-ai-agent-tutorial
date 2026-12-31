# 개인비서 에이전트 개발 따라하기: 예제코드

위키독스 책 [개인비서 에이전트 개발 따라하기](https://wikidocs.net/book/22835)의 실습 코드입니다. 기억하고, 먼저 제안하고, 스스로 일하는 개인비서 하나를 V0에서 V10까지 발전시킵니다.

<img src="cover/book-cover.png" alt="개인비서 에이전트 개발 따라하기 표지" width="240">

> 책을 집필하면서 절 단위로 코드를 추가합니다. 지금은 11-4까지 들어 있습니다.

## 준비

Python 3.12 이상과 [uv](https://docs.astral.sh/uv/)가 필요합니다. GPU는 없어도 됩니다.

```bash
git clone https://github.com/ady95/personal-ai-agent-tutorial.git
cd personal-ai-agent-tutorial
uv sync
cp .env.example .env
```

`.env`에 API 키와 모델 이름을 채운 뒤 실습에 필요한 기능이 동작하는지 확인합니다. OpenAI 또는 OpenAI 호환 API를 사용할 수 있으며, API 사용료가 발생할 수 있습니다.

```bash
uv run python scripts/check_env.py
```

## 개인비서 실행

```bash
uv run python -m agent.mcp_client   # 처음 한 번: 외부 도구 검토
uv run python -m agent.chat
uv run python -m agent.worker       # 다른 터미널에서: 큰 일을 맡는 작업자 (06-1부터)
```

늘 켜 두려면 Docker로 실행합니다(11-4).

```bash
docker compose run --rm review      # 처음 한 번: 외부 도구 검토
docker compose up -d --build        # 작업자와 관리인
docker compose run --rm chat        # 대화
```

| 폴더 | 내용 |
|---|---|
| [agent](agent) | 책을 따라 발전하는 개인비서 |
| [servers](servers) | 직접 만든 MCP 서버 |
| [skills](skills) | 일하는 방법을 적은 Agent Skills (09-1부터) |
| [evals](evals) | 평가용 가상 기록과 채점 코드 |
| [examples](examples) | 절별 실험 코드와 합성 데이터 |
| [tests](tests) | 자동 테스트 |

## 개인비서 발전 단계

| 버전 | 개인비서의 능력 | 책의 위치 |
|---|---|---|
| V0 | 대화할 수 있다 | 02장 (02-1) |
| V1 | 실제 업무를 수행한다 | 02장 (02-2~02-4) |
| V2 | 나를 기억한다 | 03장 |
| V3 | 나의 상황을 이해한다 | 04장 |
| V4 | 여러 단계의 업무를 처리한다 | 05장 |
| V5 | 대화가 끝나도 일한다 | 06장 |
| V6 | 먼저 필요한 일을 알려준다 | 07장 |
| V7 | 권한에 따라 판단하고 행동한다 | 08장 |
| V8 | 경험으로부터 배운다 | 09장 |
| V9 | 비용과 성능을 최적화한다 | 10장 |
| V10 | 지속적으로 운영할 수 있다 | 11장 |

절별 시작 코드와 완성 코드는 `ch02-1-start`, `ch02-1-done` 같은 Git 태그로 제공합니다.

## 주의

- `.env`와 `data/` 폴더에는 API 키와 개인 기록이 들어갑니다. 커밋하지 마세요.
- 예제에 나오는 인물, 일정, 대화는 모두 가상 데이터입니다.

## 라이선스

코드는 [MIT 라이선스](LICENSE)를 따릅니다. 책 본문과 표지 이미지는 저작권자의 허락 없이 사용할 수 없습니다.
