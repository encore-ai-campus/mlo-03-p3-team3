# 서비스별 배포 경로

각 서비스의 배포 작업은 저장소 루트에서 시작합니다. 빌드 산출물과 대기 슬롯 경로는 서비스별로 지정합니다.

| 배포 대상 | Vue 빌드 디렉터리 | FastAPI 실행 디렉터리 |
| --- | --- | --- |
| SNS | `services/sns/frontend` | `services/sns/backend` |
| 관리자 | `services/admin/frontend` | `services/admin/backend` |
| 광고주 | `services/advertiser/frontend` | `services/advertiser/backend` |

- Vue는 대상 폴더에서 `npm ci`와 `npm run build`를 실행하고 `dist/`를 해당 호스트에 배포합니다.
- FastAPI 배포에는 대상 서비스의 `backend/` 디렉터리를 사용합니다. 해당 디렉터리의 가상환경에서 `python -m pip install -r requirements.txt`로 설치하고 `python -m uvicorn main:app`으로 실행합니다. 컨테이너로 배포할 경우 이 디렉터리를 Docker 빌드 컨텍스트로 사용합니다.
- HAProxy는 호스트별로 대상을 구분합니다. 각 호스트의 `/api/`는 그 서비스의 FastAPI로, 화면 요청은 해당 Nginx로 전달합니다. SNS WebSocket도 SNS FastAPI에 전달합니다. 관리자에서 쓰는 게시물 미디어는 동일한 미디어 저장소를 참조하도록 각 Nginx의 `/media/` 경로를 설정합니다.
- SNS 호스트의 기존 `/admin` 즐겨찾기를 유지하려면 관리자 호스트로 리다이렉트합니다. 관리자와 광고주는 각 호스트에서 로그인합니다.
- 서버별 `ALLOWED_ORIGINS`와 `COOKIE_SECURE=1`을 설정합니다. 각 대기 슬롯에서 화면과 `/api/health`를 확인한 뒤 트래픽을 전환합니다.
- DB 마이그레이션은 [공통 설치·검증 절차](../../database/schema/README.md)를 따릅니다.
