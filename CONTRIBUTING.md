# TMI 기여 가이드

코드와 문서 변경은 최신 `develop`에서 시작해 `develop` 대상 풀 리퀘스트(PR)로 제출합니다. 앱을 처음 실행한다면 [로컬 실행 안내](infra/local/README.md)를 먼저 확인하세요.

## 1. 작업 범위 정하기

[기존 이슈](https://github.com/encore-ai-campus/mlo-03-p3-team3/issues)와 [열린 PR](https://github.com/encore-ai-campus/mlo-03-p3-team3/pulls)에서 같은 작업을 진행 중인지 확인하세요. 새 기능이나 버그 수정에 해당하는 이슈가 없다면 [이슈 양식](docs/development-guide.md#github-이슈-작성-양식)에 따라 목적과 완료 기준을 적으세요. 버그는 재현 순서, 기대한 결과와 실제 결과를 함께 알려 주세요.

[프로젝트 구조](docs/project-structure.md)와 [서비스 분담](docs/team/service-roles.md)에서 변경할 파일의 담당 영역을 확인하세요. 여러 앱이 함께 쓰는 파일이나 계약은 [리뷰 기준](docs/team/guideline.md#8-pr리뷰배포)에 따라 담당자와 변경 범위를 조율하세요.

## 2. 작업 브랜치 만들기

저장소 루트에서 `git status`로 기존 작업을 확인하세요. 다음은 게시글 기능을 개발하는 예시입니다. `feat/posts`는 작업에 맞는 새 브랜치 이름으로 바꾸세요.

```bash
git fetch origin develop
git switch -c feat/posts origin/develop
```

## 3. 변경 사항 검증하기

| 작업 | 함께 확인할 내용 |
| --- | --- |
| 앱·API | [SNS](services/sns/README.md), [관리자](services/admin/README.md), [광고주](services/advertiser/README.md) 중 영향을 받는 앱의 화면·API·테스트와 관련 명세 |
| DB | [스키마 변경 승인과 검증 절차](docs/development-guide.md#db-변경과-pr-전-확인), 신규 설치와 기존 데이터 업그레이드 |
| 데이터 레이크 | [기존 표 검색과 중복 확인](docs/data/table-rules.md), [데이터 PR 양식](.github/PULL_REQUEST_TEMPLATE/data.md) |
| 문서 | [문서 작성 가이드](docs/style-guide.md), [문서 홈](docs/README.md)에서 연결되는 경로, 명령 예시와 예상 결과 |

[개발 의존성](docs/development-guide.md#로컬-개발)을 설치한 뒤 저장소 루트에서 전체 검사를 실행하세요.

```bash
python scripts/verify.py
```

[검사 범위와 CI](docs/development-guide.md#검사와-ci)를 참고해 실패, 테스트 0건, 미실행을 구분하세요. 커밋 전에 변경 파일을 확인하고 실제 환경 설정 파일, 인증 정보, 개인정보가 포함된 로그를 제외하세요.

## 4. PR 제출하기

1. 이번 작업에 해당하는 변경만 커밋하고 작업 브랜치를 푸시하세요.
2. [PR 작성 양식](docs/development-guide.md#pr-작성-양식)에 따라 관련 이슈, 변경 내용, 실행한 명령과 결과, 확인하지 못한 항목을 적으세요.
3. 대상 브랜치가 `develop`인지 확인하고 [유형·영역·서비스 라벨](docs/development-guide.md#github-라벨)을 지정하세요.
4. 리뷰 의견과 필수 검사 결과를 확인하세요. 배포가 필요한 변경은 [별도 릴리스 절차](docs/development-guide.md#배포와-버전-관리)를 따릅니다.
