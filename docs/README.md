# 기록

작업 규칙은 [conventions.md](conventions.md), 기록 원칙은 [record-principles.md](record-principles.md).

## 개발 일지

- [2026-10-23](devlog/2026-10-23.md) 주제와 작업 규칙 정함
- [2026-10-24](devlog/2026-10-24.md) 데이터 소스를 다나와로 바꾸고 수집기 구현, 로컬 첫 수집
- [2026-10-25](devlog/2026-10-25.md) 연습 쇼핑몰과 두 번째 수집 대상, 포털 직접 제어와 스케줄러
- [2026-11-01](devlog/2026-11-01.md) 분석 데이터 방향과 외부 실데이터 검증 계획, Neon 용량 측정
- [2026-11-02](devlog/2026-11-02.md) 분석 검증용 외부 데이터 확보 (TCPD, TCPDBench, 참가격)
- [2026-11-03](devlog/2026-11-03.md) 기록 원칙의 커밋 전 확인을 병합 후 확인으로 바꿈
- [2026-11-04](devlog/2026-11-04.md) 다나와 페이지 개편 대응, 참가격·KOSIS 키와 Cavallo 자료 받음, AN-0004, 포털 가격 신호
- [2026-11-05](devlog/2026-11-05.md) 11-04 저녁~11-05 새벽 수집 누락 원인 조사 (TS-0006)
- [2026-11-11](devlog/2026-11-11.md) 다나와 403 차단, 다나와 정기 수집 중지 (TS-0007)
- [2026-11-24](devlog/2026-11-24.md) 분석 노트를 포트폴리오용으로 정리 (의뢰인용, 개발자용)
- [2026-11-26](devlog/2026-11-26.md) 이슈·PR·병합을 gh로 바꿈
- [2026-12-04](devlog/2026-12-04.md) 레코드 수집 작업과 데이터 점검, 연습 쇼핑몰 구조 변경 규칙, AN-0006, 기준 다시 잡기와 문제 구간 알림, AN-0007
- [2026-12-09](devlog/2026-12-09.md) 생필품 가격 브리프와 참가격 레코드 작업 (ADR-0017)
- [2026-12-10](devlog/2026-12-10.md) 수집 워크플로에 참가격 수집과 가격 브리프 (하루 한 번), 관측 테이블과 이력 채워 넣기 (ADR-0018), 단위가격과 평소 가격 (ADR-0019), 브리프 카드 채점 (ADR-0020), AN-0009 새 카드, AN-0010 기준선·구간
- [2026-12-11](devlog/2026-12-11.md) 데이터 이용 조건 확인, 전조 신호 설계 (ADR-0023), AN-0012, 원가 지표 수집 (ADR-0024)

## 기술 결정 (ADR)

- [ADR-0001](adr/0001-tech-stack.md) 기술 스택: Python(FastAPI) 백엔드, Next.js 웹, PostgreSQL
- [ADR-0002](adr/0002-real-data-source.md) 실데이터 소스: 네이버 쇼핑 검색 API (폐기, API 종료)
- [ADR-0003](adr/0003-collector-runtime.md) 수집기 실행 위치: GitHub Actions + Neon (주기 실행 방식은 ADR-0006으로 대체)
- [ADR-0004](adr/0004-real-data-source-alternatives.md) 실데이터 소스: 다나와 직접 수집, 수집 원칙
- [ADR-0005](adr/0005-collector-data-model.md) 다나와 수집 범위와 저장 구조, SQLAlchemy + Alembic
- [ADR-0006](adr/0006-external-cron-trigger.md) 수집 주기 실행: 외부 cron이 workflow_dispatch 호출
- [ADR-0007](adr/0007-collection-monitoring.md) 수집 감시와 알림: Healthchecks.io
- [ADR-0008](adr/0008-portal-api-structure.md) 포털 API 구조: 동기 엔드포인트, 읽기 전용 경로
- [ADR-0009](adr/0009-portal-web-structure.md) 포털 웹 구조: Next.js 서버 컴포넌트, OpenAPI 타입
- [ADR-0010](adr/0010-mock-shop.md) 연습 쇼핑몰: 수집 작업 안에서 띄우고, 규칙으로 정한 가격을 크롤링
- [ADR-0011](adr/0011-portal-control-and-scheduler.md) 포털 직접 제어와 스케줄러: Actions 유지, 주기와 실행 요청은 DB, 수집 대상 기준은 DB
- [ADR-0012](adr/0012-collect-single-job.md) 수집 워크플로를 한 job으로: 비공개 저장소의 Actions 사용 시간 줄이기
- [ADR-0013](adr/0013-validation-datasets.md) 분석 검증용 외부 실데이터: TCPD·TCPDBench, 참가격, 통계청 지수
- [ADR-0014](adr/0014-price-signals-on-request.md) 가격 신호는 저장하지 않고 API 요청 때 계산
- [ADR-0015](adr/0015-record-jobs-and-data-checks.md) 레코드 수집 작업: 새 테이블(JSONB), 관대한 파서 + 데이터 점검(건수, 빈 값), 걸린 실행은 격리
- [ADR-0016](adr/0016-record-rebaseline-and-incident-alerts.md) 레코드 작업: 받아들인 실행부터 건수 기준 다시 잡기, 알림은 문제 구간 단위(/fail 한 번, 진행 중 /log)
- [ADR-0017](adr/0017-price-brief.md) 생필품 가격 브리프: 참가격 레코드 작업, AN-0008을 통과한 카드만 내보내기
- [ADR-0018](adr/0018-price-observations.md) 참가격 관측 테이블: 통과한 실행을 중복 없는 시계열로, 2년치 이력 채워 넣기
- [ADR-0019](adr/0019-unit-and-regular-price.md) 단위가격(참가격 기준량당)과 평소 가격(최근 6번 조사의 세일 아닌 최빈값), 브리프에 넣기
- [ADR-0020](adr/0020-brief-live-scoring.md) 브리프 카드를 남기고 다음 조사일로 채점, 실제 적중률을 브리프에 보이기
- [ADR-0021](adr/0021-purpose-driven-insights.md) 목적에 맞는 인사이트를 신뢰도와 함께 내주는 구조 (1단계 구현)
- [ADR-0023](adr/0023-leading-price-signals.md) 인상 발표보다 앞선 신호: 원가 → 발표 → 매장 반영 사슬, 데이터 이용 조건 (제안)
- [ADR-0024](adr/0024-cost-series.md) 원가 지표 수집: World Bank 원자재 월별 가격, ECOS 환율·물가지수를 `cost_series`로
- [ADR-0025](adr/0025-trust-indicators.md) 신뢰도 지표: 근거 카드, 사전 등록 대장, 시험한 신호와 다중 검정 보정, 실제 성적 감시, 데이터 상태, 바뀐 기록 (제안)

## 트러블슈팅

- [TS-0001](troubleshooting/0001-amended-commit-already-pushed.md) push된 커밋을 amend해서 로컬과 원격 브랜치가 갈라짐
- [TS-0002](troubleshooting/0002-setup-uv-major-tag-missing.md) CI가 시작하자마자 실패, setup-uv@v10을 찾지 못함
- [TS-0003](troubleshooting/0003-scheduled-workflow-not-running.md) 수집 워크플로 예약 실행이 돌지 않음
- [TS-0004](troubleshooting/0004-next-route-types-missing-in-ci.md) CI에서만 PageProps, LayoutProps 타입을 못 찾음
- [TS-0005](troubleshooting/0005-danawa-seller-list-missing.md) 다나와 수집이 실행마다 번갈아 "판매처 목록을 찾지 못함"으로 실패
- [TS-0006](troubleshooting/0006-healthchecks-down-dns-and-missing-run.md) 11-04 저녁~11-05 새벽 수집이 세 번 빠짐: 러너 DNS 실패, GitHub API 500, cron-job.org 호출 누락
- [TS-0007](troubleshooting/0007-danawa-403-blocked.md) 다나와가 수집기에 403(차단)을 돌려줌, 다나와 정기 수집 중지

## 분석 노트

- [AN-0001](analysis/0001-danawa-first-week.md) 다나와 1주 가격 변동: 시간당 10.7% 변동, 큰 하락은 저녁에 몰림, 배송비 파싱 버그 발견
- [AN-0002](analysis/0002-change-point-validation.md) 급락·변화 감지 검증: TCPDBench 점수 재현, 공개 알고리즘 14개와 비교, 알림 규칙 5%·2시간, MBIC 벌점으로 R pelt 재현(#40)
- [AN-0003](analysis/0003-store-prices-and-discounts.md) 판매점 간 가격 비교와 할인 판별: 대형 체인은 점포 가격이 같음, 가격만으로 세일 판별 F1 0.7 안팎, 최저가의 절반은 세일
- [AN-0004](analysis/0004-price-history-and-benchmarks.md) 참가격 2년 이력과 대조: 평소 가격 비교로도 세일 재현율 0.2 안팎, 다른 판매처 대비가 0.49, 통계청 품목 지수와 방향 75% 같음, Cavallo(2017) 표 재현
- [AN-0005](analysis/0005-portal-price-signals.md) 포털 가격 신호 확인: 최저가 변화는 AN-0002 규칙과 같은 위치, 다른 판매처 대비는 원래 싼 판매처에 붙음(연습 쇼핑몰 정밀도 0.52), 현금가를 비교에서 뺌
- [AN-0006](analysis/0006-record-data-checks.md) 레코드 작업 데이터 점검: 연습 쇼핑몰 구조 변경 4종 모두 잡음, 다나와 판매처 행 수에서 80% 기준은 1.38%에 걸리고 모두 11-03 개편 뒤
- [AN-0007](analysis/0007-incident-alerts.md) 문제 구간 알림: 다나와 down 메일 130 → 35통, 받아들이기는 10행·7행이 섞여 나오는 상품에 효과 거의 없음
- [AN-0008](analysis/0008-price-brief-backtest.md) 가격 브리프 카드 백테스트: 2회 연속 최저가 체인 84.5% 유지, 일시 할인·인상·품목 방향 카드는 탈락
- [AN-0009](analysis/0009-new-brief-cards.md) 새 브리프 카드: 전체 최저가 체인·체인 위치 변화·분류별 단위가격 최저·이마트/현대 인상 유지 통과, 평소 가격 복귀는 탈락
- [AN-0010](analysis/0010-baselines-and-intervals.md) 브리프 카드 기준선·구간 재평가: 최저가 체인 2종·분류별 단위가격 최저는 검증됨, 전체 최저가 체인은 단순 규칙보다 낫지 않음
- [AN-0011](analysis/0011-price-hike-pass-through.md) 제조사 인상 발표의 소매가 반영: 아직 안 올린 체인도 6주 안에 71% 인상(발표 없는 상품 30%), 구간이 넓어 근거 약함
- [AN-0012](analysis/0012-chain-and-maker-spread.md) 한 체인이 먼저 올리면, 한 제조사 상품이 여럿 오르면 나머지도 따라 오르나 (둘 다 탈락)
- [AN-0013](analysis/0013-cost-pressure-to-cpi.md) 원자재 원화 가격이 크게 오르면 그 품목 물가가 몇 달 뒤 더 오르나: 수입물가 품목 급등 뒤 12개월 안 86%로 검증됨, 원자재 국제 가격은 근거 약함
- [AN-0014](analysis/0014-validity-review.md) 분석 시스템 타당성 점검: 통계 장치는 BY·이동 블록에서도 결론 유지, 위협은 매입처 질문 틀과 자료의 어긋남과 백테스트의 표본 밖 한계, 최저가 체인 적중의 27~30%가 공동 1위
- [AN-0015](analysis/0015-blind-holdout.md) 처음 보는 과거 자료(2021~2024)로 브리프 카드 블라인드 시험. 검증된 예측 셋 모두 재현

## 포트폴리오

- [포트폴리오용 정리](portfolio/README.md) 분석 노트 AN-0001~0005 요약: 의뢰인용, 개발자·채용 담당용
