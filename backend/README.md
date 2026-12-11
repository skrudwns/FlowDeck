# backend

FlowDeck 백엔드. 다나와와 연습 쇼핑몰 가격 수집기, 스케줄러, 포털 API가 들어 있다.

## 로컬 실행

```bash
docker compose up -d          # 저장소 루트에서. Postgres 17이 localhost:5433에 뜬다
cp .env.example .env          # backend/에서. DATABASE_URL이 로컬 DB를 가리킨다
uv sync
uv run alembic upgrade head   # 테이블 생성
```

## 수집기

```bash
uv run flowdeck products sync targets/danawa.txt   # 대상 목록 파일을 DB에 반영
uv run flowdeck products add 109680239             # 다나와 수집 대상 추가 (중지된 상품이면 재개)
uv run flowdeck products deactivate 109680239      # 수집 중지 (기록은 남김)
uv run flowdeck products list
uv run flowdeck collect                            # 다나와 한 번 수집
uv run flowdeck collect --source mockshop          # 연습 쇼핑몰 한 번 수집 (쇼핑몰을 먼저 띄운다)
uv run flowdeck records collect --job mockshop-list # 레코드 작업 한 번 실행과 데이터 점검
uv run flowdeck records show --job mockshop-list    # 마지막 통과 실행의 레코드
uv run flowdeck records accept 42                   # 격리된 실행을 받아들이고 건수 기준 다시 잡기
uv run flowdeck records collect --job chamgagyeok-prices  # 참가격 최근 조사일 두 개 (새 조사일 없으면 건너뜀)
uv run flowdeck brief --out brief.md --csv brief.csv --keyword 라면 우유  # 생필품 가격 브리프
uv run flowdeck chamgagyeok backfill --since 2024-11-01  # 관측 테이블에 없는 과거 조사일 채워 넣기
uv run flowdeck chamgagyeok sync                    # 통과한 실행을 관측 테이블로 다시 옮기기
uv run flowdeck chamgagyeok status                  # 관측 테이블 요약
uv run flowdeck records collect --job cost-worldbank  # World Bank 원자재 월별 가격, 최근 24개월
uv run flowdeck records collect --job cost-ecos       # ECOS 환율·물가지수, 최근 3개월 (ECOS_KEY 필요)
uv run flowdeck costs backfill --since 2010-01-01     # 원가 지표 이력 한 번 채워 넣기
uv run flowdeck costs status                          # 원가 지표 시계열 요약
```

- 연습 쇼핑몰은 `mock-shop/`에서 `uv run mock-shop serve --port 8020`으로 띄운다. 다른 주소면 `--mockshop-url`. 상품은 쇼핑몰 목록 페이지에서 찾으므로 대상 목록 파일이 없다 (`docs/adr/0010-mock-shop.md`).

- 다나와 수집 대상은 DB가 기준이다. 포털이나 위 명령으로 바꾸고, 바꾼 내용은 `audit_log`에 남는다. 2026-10-25 전에는 `targets/danawa.txt` 파일이 기준이었다 (`docs/adr/0011-portal-control-and-scheduler.md`).
- `uv run flowdeck plan --trigger schedule`은 DB의 주기와 수동 실행 요청을 보고 이번에 돌 작업을 정한다. 수집 워크플로의 첫 단계다.
- 운영 수집은 GitHub Actions(`.github/workflows/collect.yml`)에서 Neon DB로 돈다. 외부 cron 서비스(cron-job.org)가 매시 17분에 GitHub API로 이 워크플로를 실행하고, 워크플로는 `plan` 결과에 따라 작업을 돌린다. GitHub 예약 실행은 이 저장소에서 돌지 않아서 쓰지 않는다 (`docs/adr/0006-external-cron-trigger.md`).
- 수집이 끝나면 결과를 판정해서 Healthchecks.io에 신호를 보낸다. 문제가 있으면 `/fail`, 신호가 끊기면 Healthchecks.io가 알린다. 신호 주소는 `HEALTHCHECK_URL`이고, 없으면 보내지 않는다 (`docs/adr/0007-collection-monitoring.md`). 워크플로는 다나와에 `HEALTHCHECK_URL`, 연습 쇼핑몰에 `MOCKSHOP_HEALTHCHECK_URL` Secret을 넘긴다.
- 레코드 작업(`flowdeck.records`)은 가격과 무관한 수집기를 돌린다. 수집기는 레코드와 필드 선언만 돌려주고, 건수와 필수 필드 빈 값 비율을 점검해 걸린 실행은 격리한다. 신호는 `RECORDS_HEALTHCHECK_URL`로 문제 구간 단위로 보낸다: 시작에 `/fail`, 진행 중에 `/log`, 3번 연속 통과하거나 받아들이면 성공. 아직 정기 실행에는 넣지 않았다 (`docs/adr/0015-record-jobs-and-data-checks.md`, `docs/adr/0016-record-rebaseline-and-incident-alerts.md`).
- 생필품 가격 브리프(`flowdeck.brief`)는 관측 테이블(`price_observations`)의 최근 조사일 두 개를 읽어 마크다운과 CSV를 만든다. 관측 테이블에는 `chamgagyeok-prices`의 통과한 실행과 처음 채워 넣은 이력이 중복 없이 들어 있다 (`docs/adr/0018-price-observations.md`). 상품 표에는 단위가격과 그 체인 평소 가격 대비 비교가 붙는다 (`docs/adr/0019-unit-and-regular-price.md`). `--record`를 주면 카드를 남기고, 다음 조사일이 들어온 지난 카드를 채점해 실제 적중률을 브리프에 보인다. 정기 실행에서만 켠다 (`docs/adr/0020-brief-live-scoring.md`). 카드마다 적중률, 95% 구간, 단순 규칙 기준선, 등급은 `flowdeck.brief.catalog` 한곳에 있다 (AN-0010). `--answers answers.json`은 브리프를 질문 틀·종류·근거가 붙은 답 항목으로 남긴다 (ADR-0021). 카드는 AN-0008 백테스트를 통과한 최저가 체인 카드와 체인별 가격 범위뿐이다. 참가격 작업은 `DATA_GO_KR_KEY`가 필요하다 (`docs/adr/0017-price-brief.md`).
- 원가 지표(`flowdeck.costs`)는 World Bank 원자재 월별 가격(CC BY 4.0)과 ECOS 환율·소비자물가·수입물가(원화기준)·생산자물가(약관 제5조① 상업적 이용 가능)를 `cost_series`에 월별로 모은다. 수집 워크플로가 월요일 09시 호출에만 돈다. 출처 표시: "The World Bank: Commodity Price Data (The Pink Sheet)", "한국은행 경제통계시스템(ECOS)" (`docs/adr/0024-cost-series.md`).
- 지키는 원칙: 소수 상품, 요청 사이 3초, robots.txt 확인, 403/429를 받으면 멈춤, 가격·판매처·시각만 저장. 자세한 이유는 `docs/adr/0004-real-data-source-alternatives.md`.

## 포털 API

```bash
uv run uvicorn flowdeck.api.app:app --reload   # http://localhost:8000/docs
```

상품 목록과 최근 결과, 가격 이력, 수집 한 번의 판매처 가격, 수집 실행 이력을 준다. 경로와 규칙은 `docs/adr/0008-portal-api-structure.md`.

제어 경로(수동 실행 요청, 주기 변경, 다나와 대상 추가·중지, 변경 이력)는 `docs/adr/0011-portal-control-and-scheduler.md`. 인증이 없으니 내 컴퓨터에서만 띄운다.

### 운영 수집을 제어할 때: Neon에 붙여 띄우기

수집 워크플로는 Neon을 본다. 포털에서 바꾼 주기, 대상, 실행 요청이 운영 수집에 반영되려면 API도 Neon에 붙어야 한다.

```bash
# backend/.env.neon (커밋하지 않는다. .gitignore의 .env.*)
DATABASE_URL=postgresql://...neon.tech/...   # GitHub Secret DATABASE_URL과 같은 주소
PORTAL_GITHUB_TOKEN=github_pat_...            # 이 저장소의 Actions 읽기·쓰기만 가진 fine-grained token
```

```bash
uv run uvicorn flowdeck.api.app:app --env-file .env.neon --port 8010
```

- `--env-file`로 넣은 값이 `.env`보다 먼저다. 빠진 값은 `.env`에서 읽는다.
- 토큰이 있으면 수동 실행 요청 때 워크플로를 바로 실행하고, 없으면 요청만 남겨서 다음 정기 호출(매시 17분) 때 실행된다.
- 여기서 바꾼 것은 운영 데이터다. 다나와 수집 대상과 주기가 바로 바뀐다.
- 열어 둔 DB 연결이 Neon compute를 깨워 두는지는 Neon 문서에서 확인하지 못했다. 쓰지 않을 때는 API를 끈다. #12에서 사용량을 보며 확인한다.

### 개발할 때: 로컬 DB

`.env`의 `DATABASE_URL`이 로컬 DB면 토큰이 있어도 GitHub 바로 실행을 하지 않는다. 요청은 로컬 DB에 남고, 로컬에서 `flowdeck plan`, `flowdeck collect`로 처리한다.

## 테스트

```bash
uv run pytest
```

수집 실행 테스트는 로컬 Postgres의 `flowdeck_test` DB를 쓴다. DB가 떠 있지 않으면 해당 테스트는 건너뛴다.
