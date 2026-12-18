---
name: team-git-workflow
description: "PRO_3 이슈 등록, 기능 PR, 배포 PR, 병합 전 검사에 사용한다. 단순 코드 질문과 읽기 전용 검토에는 원격 변경을 하지 않는다."
---

# team-git-workflow

1. AGENTS.md와 docs/development-guide.md에서 대상 브랜치, 이슈·PR 양식과 승인 조건을 확인한다. git status -sb, git remote -v(인증정보 제외), gh auth status로 작업 위치와 권한을 확인한다.
2. 같은 작업의 이슈와 PR을 검색해 중복을 피한다. 구현 요청이면 기존 이슈를 연결하거나 팀 양식으로 등록한다. 최신 origin/develop에서 feat/<작업명>을 만든다. 미커밋 작업이 있으면 별도 worktree를 사용한다.
3. git diff --check와 저장소 루트의 python scripts/verify.py(또는 변경 영역 대상)를 실행한다. 테스트 0건, 미실행, 실패를 구별한다. git diff --cached --stat으로 요청 파일만 확인한 뒤 커밋한다.
4. 기능 PR은 develop 대상으로 type 라벨 하나와 관련 area·service 라벨을 지정한다. 이슈 번호, 변경 범위, 명령과 결과, 남은 위험을 기록한다. GitHub Actions CI(backend·frontend·repo) 결과를 확인하고, 필수 검사와 팀 병합 규칙을 따르고 실제 병합 후 완료한 이슈만 종료한다.
5. 배포 요청이면 git log --oneline origin/main..origin/develop 및 git diff --stat origin/main...origin/develop으로 전체 범위를 검토한다. develop → main PR에 배포 대상 deploy 라벨, 비활성 슬롯 deploy: blue 또는 deploy: green 하나, release 라벨 하나를 붙이고 Deploy labels 검사 통과를 확인한다. 병합 후 Release 워크플로가 만든 vX.Y.Z 태그를 보고한다. 팀 리뷰와 명시적 병합 요청을 확인한다. main 직접 푸시와 강제 푸시는 하지 않는다.
6. 이슈·PR 링크, 커밋, 검사 결과와 미완료 단계를 보고한다. 인증 오류에는 토큰을 요청하지 않는다.
