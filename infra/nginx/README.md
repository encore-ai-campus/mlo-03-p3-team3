# Nginx 가상 호스트와 공용 미디어

2026-12-24에 확인한 Nginx 1.24 두 대의 설정 사본이다. 두 서버에 같은 서비스별 가상 호스트를 두고 [HAProxy](../haproxy/README.md)가 내부 포트를 선택한다.

| 화면 | 설정 | 포트 | 웹 루트 | 미디어 설정 |
| --- | --- | --- | --- | --- |
| SNS | [tmi-sns.conf](sites-available/tmi-sns.conf.example) | 8080 | `/var/www/html` | 포함 |
| 관리자 | [tmi-admin.conf](sites-available/tmi-admin.conf.example) | 8081, 80 | `/var/www/tmi-admin` | 포함 |
| 광고주 | [tmi-advertiser.conf](sites-available/tmi-advertiser.conf.example) | 8082, 80 | `/var/www/tmi-advertiser` | 예제에 추가. 적용본 확인 필요 |

- 8080~8082에서 Host가 포트와 맞지 않으면 [기본 블록](sites-available/tmi-default.conf.example)이 404를 반환한다.
- 서비스별 블록에 직접 보낸 `/api`·`/api/` 요청과 `/assets/` 아래의 없는 파일은 404를 반환한다. Vue 화면 경로는 `index.html`로 연결한다. `/index.html` 요청 시 파일이 없으면 503을 반환한다.
- [Jenkins 화면 설치 스크립트](../jenkins/install_frontend.sh)는 80번에서 Host별 응답과 배포한 `index.html`을 비교한다. SNS는 기존 기본 사이트가 이 요청을 받고 관리자와 광고주는 각 가상 호스트가 받는다.

## 파일 배치

[nginx.conf](nginx.conf.example)는 `/etc/nginx/conf.d/*.conf`와 `/etc/nginx/sites-enabled/*`를 읽는다. 두 서버 모두 `sites-available` 아래의 `tmi-*.conf` 네 개와 아래 기본 사이트 하나를 `sites-enabled`에서 링크한다. 백업은 두 include 경로 밖에 둔다.

공통 파일의 `ssl_protocols`는 원본에 남은 설정이다. 이 사본의 가상 호스트는 HTTP로 수신하며 외부 HTTPS 연결은 HAProxy에서 처리한다.

| 서버 | `sites-available/default`에 해당하는 사본 | 80번의 차이 |
| --- | --- | --- |
| 1번 | [default-1](sites-available/default-1.example) | IPv4·IPv6 기본 서버에서 SNS 화면 제공 |
| 2번 | [default-2](sites-available/default-2.example) | 초기 설정의 `/api/` 프록시가 남아 있음 |

2번의 `LEGACY_API_HOST`는 기존 기본 사이트 전용이다. 서비스별 가상 호스트의 API는 HAProxy에서 처리한다.

## 미디어와 검증

[MinIO 전환](../../docs/minio-media.md) 시 두 노드의 모든 가상 호스트에서 같은 include에 [차단 설정](snippets/tmi-media-s3.conf.example)을 사용한다. 광고주 사이트와 80번 기본 사이트까지 직접 접근이 404인지 확인한다.

기본 로컬 모드의 [공통 설정](snippets/tmi-media.conf.example)은 `/media/`를 `/srv/tmi/media/`에 연결한다. 1번의 로컬 스토리지를 2번이 같은 경로에 NFS로 마운트한다. 웹 화면을 배포할 때 이 경로에 파일을 복사하지 않는다. `findmnt -T /srv/tmi/media`로 마운트를 확인하고 양쪽에서 같은 이미지의 HTTP 상태와 크기를 비교한다.

[빈 변수 목록](.env.example)의 세 Host는 HAProxy와 일치시킨다. `NGINX_USER`는 워커 실행 계정이다. 예제는 원본 디렉터리 구조를 보여 주며 `.example` 파일에 실제 값을 채워 커밋하지 않는다. 치환할 때는 목록에 있는 변수만 지정해 `$uri`, `$host` 등 Nginx 변수를 보존한다.

저장소 루트에서 `bash infra/haproxy/check-config.sh`를 실행하면 두 서버의 기본 사이트를 각각 포함한 설정을 검사한다. [검사 환경과 범위](../haproxy/README.md#격리-검사)를 참고한다.
