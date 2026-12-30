"""오늘 날짜: 예제 데이터와 맞추거나 시간을 앞당겨 실험할 수 있게 한곳에서 정한다."""

import os
from datetime import date, datetime


def today() -> date:
    """AGENT_TODAY가 있으면 그 날짜를, 없으면 실제 오늘을 돌려준다."""
    value = os.getenv("AGENT_TODAY")
    return date.fromisoformat(value) if value else date.today()


def today_text(day: date | None = None) -> str:
    day = day or today()
    return f"{day} {'월화수목금토일'[day.weekday()]}요일"


def now() -> datetime:
    """날짜는 today를 따르고 시각은 실제 시각을 쓴다."""
    return datetime.combine(today(), datetime.now().time())
