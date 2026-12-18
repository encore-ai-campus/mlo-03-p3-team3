---
name: team-jenkins
description: "PRO_3 Jenkins 빌드가 실제 배포됐는지 확인하거나 배포 전 조건과 실패 단계를 진단할 때 사용한다."
---

# team-jenkins

기본 동작은 조회다. 파이프라인 실행, 재시작, 설정 변경, 롤백은 각각 요청 범위를 확인한다. 팀에서 제공한 Jenkins 주소와 기존 인증을 사용한다. 접근 권한이 없으면 상세 로그를 확인하지 못했다고 표시한다.

1. PR 단계 검사는 GitHub Actions CI이고 배포는 Jenkins다. CI 통과를 배포 성공으로 간주하지 않는다. GitHub 병합 SHA, PR 출발·대상, deploy: backend·frontend 대상 라벨, deploy: blue·green 슬롯 라벨, release 라벨과 Release 워크플로가 만든 vX.Y.Z 태그를 기록한다. 저장소의 Jenkinsfile과 Jenkins Job 설정 중 실제 사용 중인 정의를 확인한다.
2. mlo-03/backend와 mlo-03/frontend에서 시작 원인, 번호, Checkout SHA, deploy 또는 skip 결정을 대조한다. 최신 번호와 SUCCESS만 보고 배포로 간주하지 않는다.
3. 백엔드 전제 조건은 파이프라인의 unit, WorkingDirectory, 실행 사용자, 가상환경과 실제 포트 점유 프로세스다. systemctl show sns-fastapi.service -p LoadState -p ActiveState -p WorkingDirectory -p User 와 ss -lntp 결과를 대조한다. Uvicorn이 응답해도 unit이 없으면 사전 검사 실패 위험을 명시한다.
4. 서버별 전송·재시작·헬스 체크를 시간순으로 확인한다. 프론트는 index.html과 참조 자산, 백엔드는 /api/health와 /openapi.json, HAProxy 경유 응답을 비교한다. 쓰기 API를 호출하지 않는다.
5. Blue와 Green 각각의 버전과 활성 대상을 확인하고, 슬롯 라벨이 가리킨 쪽에 배포됐는지 대조한다. 결과(빌드 번호·활성 슬롯)는 해당 GitHub Release 설명에 덧붙이도록 보고한다. backup 설정과 실제 트래픽 전환 증거를 구분한다. 한쪽 실패 시 버전 혼재, 이전 API 호환성과 개별 복원 여부를 기록한다.
6. Job·빌드 번호 | SHA | 배포·생략·실패·미확인 | 서버별 근거 | 다음 조치 순으로 보고한다. 로그는 인증정보를 제거한 최소 구간만 인용한다.
