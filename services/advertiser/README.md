# TMI 광고주

관리자가 광고주 레코드에 연결한 SNS 계정으로 로그인해 본인 광고주의 캠페인을 만들고 심사를 요청합니다. 집행 성과와 청구 내역도 같은 계정으로 조회합니다.

DB와 앱을 함께 실행하려면 [로컬 Compose](../../infra/local/README.md)를 사용하세요. 아래에서는 MariaDB를 준비한 뒤 백엔드와 프론트엔드를 각각 실행합니다.

| 실행 방법 | 화면 | FastAPI 문서 |
| --- | --- | --- |
| 직접 실행 | [localhost:5175](http://localhost:5175/) | [localhost:8002/docs](http://localhost:8002/docs) |
| Compose | [localhost:15175](http://localhost:15175/) | [localhost:18002/docs](http://localhost:18002/docs) |

## 백엔드

`services/advertiser/backend/`에서 Python 3.12 이상 가상환경을 활성화하고 셸에 환경 변수를 설정하세요.

- `DATABASE_URL`에 로컬 MariaDB 연결 문자열을 지정하세요.
- 로컬 HTTP 환경에서는 `COOKIE_SECURE=0`과 `ALLOWED_ORIGINS=http://localhost:5175`을 사용하세요.
- 여러 앱을 같은 호스트에서 열 때는 `SESSION_COOKIE_NAME=tmi_advertiser_session`으로 세션 쿠키를 구분하세요.

```bash
python -m pip install -r requirements.txt
python -m uvicorn main:app --port 8002
```

컨테이너로 실행하려면 같은 폴더에서 다음 명령을 사용하세요. 이 예제로는 앱 기동을 확인할 수 있습니다. DB 요청도 확인하려면 컨테이너에서 접근 가능한 `DATABASE_URL`과 위 설정을 개인 환경 파일에 저장하고 이미지 이름 앞에 `--env-file <파일 경로>`를 추가하세요.

```bash
docker build -t tmi-advertiser .
docker run --rm -p 127.0.0.1:8002:8000 tmi-advertiser
```

## 프론트엔드

새 터미널에서 `services/advertiser/frontend/`로 이동하고 Node.js 24로 실행하세요.

```bash
npm ci
npm run dev
```

[Vite](frontend/vite.config.js)는 `/api` 요청을 기본적으로 `http://127.0.0.1:8002`에 전달합니다. API 주소를 바꾸려면 실행 전에 `TMI_BACKEND_URL`을 설정하세요.

## 연결 확인

직접 실행한 화면에서 [`GET /api/health`](http://localhost:5175/api/health)의 `status`가 `ok`이면 Vite를 통해 백엔드가 응답한 것입니다.

로그인 후 [캠페인 목록](http://localhost:5175/api/advertiser/campaigns?page=1&size=20)에서 `200`과 `items`, `page`, `size`, `total`을 확인하세요. `page`는 1부터 시작하고 `size`는 기본 20건, 허용 범위는 1~100건입니다.

광고주 연결이 없으면 `403`을 반환합니다. 정지된 광고주는 프로필을 조회할 수 있지만 캠페인 요청은 `403 ADVERTISER_SUSPENDED`로 거절됩니다. [광고주 시드](../admin/backend/tmi_admin/tools/seed_advertiser.py)는 심사 대기 중인 광고까지 승인하므로 폐기 가능한 개인용 DB에서만 사용하세요.

### 광고주 API

모든 경로의 접두사는 `/api/advertiser`입니다. 광고 심사는 [관리자 앱](../admin/README.md)에서 처리합니다.

| 작업 | 메서드와 경로 |
| --- | --- |
| [본인 광고 조회](backend/tmi_advertiser/modules/ads/advertiser.py) | `GET /campaigns`, `GET /campaigns/{campaign_id}` |
| [캠페인 작성과 편집](backend/tmi_advertiser/modules/ads/editing.py) | `POST /campaigns`, `PATCH /campaigns/{campaign_id}` |
| 심사 요청 | `POST /campaigns/{campaign_id}/submit` |
| 성과와 보고서 조회 | `GET /dashboard`, `GET /reports`, `GET /reports/insights` |
| [청구 요약과 거래 내역 조회](backend/tmi_advertiser/modules/ads/billing.py) | `GET /billing/summary`, `GET /billing/transactions` |

## 테스트와 API

`frontend/`에서 `npm run lint`, `npm run test`, `npm run build`를 실행하세요. 백엔드 검사 환경은 [공통 개발 규칙](../../docs/development-guide.md#검사와-ci)을 따르세요. [API 설계 문서](../../docs/design/api-spec.md)와 상단의 FastAPI 문서에서 요청과 응답을 확인할 수 있습니다.
