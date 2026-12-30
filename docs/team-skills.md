# PRO_3 팀 공용 스킬팩

프로젝트 루트에서 작업을 시작하세요. 팀 공용 스킬 8종의 원본은 `.agents/skills/<이름>/SKILL.md`에 있습니다. 개인 저장소 전체를 설치할 필요는 없습니다. 스킬 목록에 보이지 않으면 아래 링크의 파일을 직접 읽도록 요청하세요. 같은 이름의 개인 스킬이 있으면 프로젝트 파일 경로를 지정하세요.

| 작업과 원본 | 요청 예시 |
| --- | --- |
| [PR](../.agents/skills/team-git-workflow/SKILL.md) | $team-git-workflow 이번 변경의 대상 브랜치와 라벨을 읽기만 해서 검토해줘. |
| [배포](../.agents/skills/team-jenkins/SKILL.md) | $team-jenkins 이 PR의 SHA와 두 Job의 실제 배포 결과를 대조해줘. |
| [API](../.agents/skills/api-developer/SKILL.md) | $api-developer 게시글 API 변경이 Vue와 테스트에 미치는 영향을 찾아줘. |
| [장애](../.agents/skills/team-incident/SKILL.md) | $team-incident 배포 전후 10분 동안 두 서버의 차이를 정리해줘. |
| [DB](../.agents/skills/team-db-migration/SKILL.md) | $team-db-migration 컬럼 추가 시 이전 버전과 호환되는지 검토해줘. |
| [화면](../.agents/skills/frontend-design/SKILL.md) | $frontend-design 게시글 저장 실패 시 입력값과 포커스를 확인해줘. |
| [보안](../.agents/skills/security-review/SKILL.md) | $security-review 게시글 수정 권한 검증을 로컬 테스트 기준으로 점검해줘. |
| [구조](../.agents/skills/repo-architecture/SKILL.md) | $repo-architecture 화면 로딩과 API 요청 경로를 근거와 함께 설명해줘. |

## 팀 운영

- [AGENTS.md](../AGENTS.md)와 [공통 개발 규칙](development-guide.md)의 승인 및 검증 규칙을 따르세요. 스킬 호출로 운영 변경 권한이 생기지 않습니다.
- GitHub, SSH, Jenkins 접근이 필요한 경우 각자 허용된 계정으로 인증하세요. 별도 개인 MCP는 필수가 아닙니다. 비밀번호, 토큰, 개인 경로, 원본 콘솔 로그를 커밋하지 마세요.
- 변경 후 루트에서 `python scripts/verify_team_skills.py`로 [검증 스크립트](../scripts/verify_team_skills.py)가 확인하는 구성과 예시를 점검하세요. 헤더의 description은 한 줄의 JSON 큰따옴표 문자열로 작성하세요. 이 검사는 실제 서비스 접속이나 에이전트 동작을 검증하지 않습니다.
- 스킬만 수정할 때는 배포 라벨을 붙이지 마세요. 앱 코드와 함께 배포한다면 앱 변경 범위로 라벨을 결정하세요.
- 검증 명령은 [개발 가이드의 검사와 CI](development-guide.md#검사와-ci)를 따릅니다. 백엔드 ruff·pytest, 프론트 ESLint·Vitest·build, 전체는 `python scripts/verify.py`로 확인하세요. 스킬 안의 검증 단계도 이 명령을 사용합니다.
- 5개 서비스별로 주로 쓰는 스킬은 [서비스 분담 §5](team/service-roles.md#5-서비스별-주요-스킬)에 있습니다.
- ZIP으로 전달받았다면 기존 파일과 차이를 먼저 검토한 뒤 저장소 루트의 같은 경로로 병합하세요. 이후 팀 저장소의 버전을 기준으로 갱신하세요.

## 출처

개인 agent-skills의 api-developer, lab-jenkins, lab-incident, frontend-design, ecc-security-review, repo-architecture-walkthrough를 팀 구조에 맞게 개정했습니다. Git과 DB 절차는 팀 규칙에 맞춰 새로 작성했습니다. frontend-design과 security-review 디렉터리의 라이선스를 함께 유지합니다.
