---
name: team-db-migration
description: "MariaDB 테이블, 인덱스, 제약 조건 또는 SQLAlchemy 모델을 변경할 때 마이그레이션 순서와 구버전 호환성을 확인한다."
---

# team-db-migration

1. database/migrations의 실제 SQL과 해당 서비스 백엔드의 modules 내 모델을 비교한다. origin/main, origin/develop과 진행 중인 PR에서 같은 번호의 변경이 있는지 확인한다. 이미 적용된 SQL은 보존한다.
2. 컬럼 타입, NULL, 기본값, 인덱스, 문자셋, 기존 행 처리를 정한다. 신규 SQL과 ORM 변경을 한 PR로 묶고 API 스키마를 대조한다.
3. Blue와 Green에 구·신 코드가 공존할 수 있다. 컬럼 추가 → 데이터 보완 → 읽기 전환 → 별도 정리 순서를 검토한다. 기존 컬럼 삭제나 이름 변경은 구버전 의존성이 사라졌는지 먼저 확인한다.
4. 격리된 로컬 MariaDB에서 빈 스키마 설치와 예시 데이터가 있는 이전 버전 업그레이드를 분리 검증한다. 행 수, 제약 조건, 조회·저장, 인덱스 사용 계획과 재적용 시 동작을 확인한다. SQLite 통과만으로 MariaDB 검증을 대체하지 않는다.
5. 적용 순서, 잠금 영향, 중단 기준, 백업과 복구 절차, 검증 결과를 남긴다. DDL의 암시적 커밋을 고려한다. 공유 DB에 임의로 SQL을 적용하지 않는다. Jenkins가 SQL 파일을 복사하는지 실제 실행하는지도 구분한다.
