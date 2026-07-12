# 토스증권 Open API 문서 (링크)

이 프로젝트는 토스증권 Open API(REST)를 사용합니다. **API 스펙 원문(openapi.json 등)은 이
저장소에 재배포하지 않으며**, 아래 토스 공식 문서를 직접 참조하세요.

- 공식 문서 포털: <https://openapi.tossinvest.com/openapi-docs>
- OpenAPI 스펙(JSON): <https://openapi.tossinvest.com/openapi-docs/latest/openapi.json>
- API 레퍼런스: <https://openapi.tossinvest.com/openapi-docs/latest/api-reference>

## 코드가 사용하는 엔드포인트
`bot/client.py` 가 호출하는 엔드포인트와 응답 스키마 매핑은 최상위 `README.md` 의
**"API 스펙"** 절에 정리돼 있습니다. 필드명·스키마는 위 공식 문서 또는
`python run.py discover` 로 실제 응답을 찍어 확인하세요.

> 코드는 스펙 **v1.0.3 (OpenAPI 3.1.0)** 기준으로 검증했습니다. 토스가 스펙을 갱신하면
> 필드/제약이 달라질 수 있으니 공식 문서를 기준으로 삼으세요.
