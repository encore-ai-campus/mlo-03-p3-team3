---
name: repo-architecture
description: "PRO_3 신규 팀원 온보딩, 요청 흐름 설명, README·회의록·실제 배포 구조의 차이 분석에 사용한다."
---

# repo-architecture

1. 질문의 기준 브랜치와 커밋을 기록한다. README.md, docs/project-structure.md, 관련 meetings 문서와 실제 파일을 비교한다. 브랜치마다 문서가 다를 수 있다.
2. 화면 로딩과 데이터 요청을 분리한다. frontend/src/App.vue → views → api에서 요청을 찾고 각 서비스 백엔드의 tmi_<서비스>/main.py → modules → service → db/session.py까지 따라간다. 마이그레이션과 ORM도 대조한다.
3. 인프라 증거가 있으면 HAProxy의 경로 규칙, Nginx 정적 파일, Uvicorn 실행 방식과 MariaDB 연결을 대조한다. 설계도, 저장소 구현, 실서버 관측을 구분한다. 빈 디렉터리만으로 Kafka나 Spark가 운영 중이라고 쓰지 않는다.
4. 답변에는 작은 Mermaid 흐름도, 단계별 근거 파일과 확인 시점, 불일치 목록을 넣는다. 문서 변경 요청이 있을 때만 기존 문서 위치와 형식을 따라 수정한다. 외부 공개 자료에서 내부 주소·사용자·인증값을 제외한다.
