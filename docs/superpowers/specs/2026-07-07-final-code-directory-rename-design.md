# 최종 코드 디렉터리 이름 변경 설계

## 목표

`followup_2025_lookahead_audit/codes_latest_이재혁`을
`followup_2025_lookahead_audit/codes_latest_최종본`으로 이름 변경하고, 후속 연구 README에
최종 ISIN 정규화·causal lookahead 정정 코드의 실행 방법을 명확히 문서화한다.

## 방법

- Git 이력에서 이동으로 인식되도록 디렉터리를 이름 변경한다.
- 기존 이름을 참조하는 설계 문서와 README를 새 경로로 갱신한다.
- README에 필수 입력 파일, 경로 설정, 필터 없음/있음 실행, 테스트 명령을 추가한다.
- 보존용 `1_filter_lookahead_orig.py`는 실행 대상이 아님을 명시한다.

## 검증

- 기존 경로가 없고 새 경로가 존재하는지 확인한다.
- 저장소 내 기존 경로 참조가 남지 않았는지 검색한다.
- 최종본 회귀 테스트와 Python 컴파일을 실행한다.
