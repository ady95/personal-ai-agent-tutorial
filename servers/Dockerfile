# MCP 서버를 가둘 상자. 서버 파일과 자료는 실행할 때 필요한 것만 연결한다.
FROM python:3.12-slim
RUN pip install --no-cache-dir "mcp>=2.0" && useradd --uid 1000 agent
USER agent
ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python"]
