"""환경 변수에서 설정을 읽는다.

로컬은 backend/.env, GitHub Actions는 저장소 Secrets에서 들어온다.
.env에 더 이상 쓰지 않는 값이 남아 있어도 무시한다 (extra="ignore").
"""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: SecretStr

    # Healthchecks.io 체크 주소 (ADR-0007). 없으면 신호를 보내지 않는다.
    # 주소를 알면 누구나 가짜 신호를 보낼 수 있어서 비밀 값으로 다룬다.
    healthcheck_url: SecretStr | None = None
    # 연습 쇼핑몰 수집 체크 (ADR-0010). 다나와와 따로 둔다
    mockshop_healthcheck_url: SecretStr | None = None
    # 레코드 작업 체크 (ADR-0015). 점검에 걸리거나 차단되면 fail 신호를 보낸다
    records_healthcheck_url: SecretStr | None = None
    # 참가격 Open API 인증키 (공공데이터포털 15158701). chamgagyeok-prices 작업에서 쓴다
    data_go_kr_key: SecretStr | None = None
    # NAVER API HUB(NCP) 뉴스 검색 Client ID/Secret. price-hike-news 작업에서 쓴다 (ADR-0022)
    naver_client_id: SecretStr | None = None
    naver_client_secret: SecretStr | None = None

    # 포털에서 수집 워크플로를 바로 실행할 때 쓴다 (ADR-0011). 없으면 다음 정기 호출 때 실행된다.
    # 모두 PORTAL_ 접두어를 붙인다. Actions가 자동으로 넣는 GITHUB_TOKEN, GITHUB_REPOSITORY,
    # GITHUB_REF(refs/heads/main 형식)와 이름이 겹치면 그 값을 읽게 된다
    portal_github_token: SecretStr | None = None
    portal_github_repository: str = "skrudwns/FlowDeck"
    portal_collect_workflow: str = "collect.yml"
    portal_github_ref: str = "main"


@lru_cache
def get_settings() -> Settings:
    return Settings()
