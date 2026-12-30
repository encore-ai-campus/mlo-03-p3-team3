# TMI 파일 저장소에서 비공개 MinIO로 전환하기

운영자가 로컬 저장소의 미디어를 비공개 MinIO로 옮길 때 별도 승인을 받은 뒤 사용하는 절차입니다. 설치, 포맷, 버킷 생성, DB 변경, 원본 삭제는 포함하지 않습니다. 단일 VM과 디스크 장애에 대비해 VM 밖에 백업을 두고 복구를 시험하세요. MinIO가 관리하는 `/data/minio`에는 직접 접근하지 마세요.

1. [용량과 연결](#용량과-연결-사전-점검), 두 슬롯의 [Nginx 미디어 설정](../infra/nginx/README.md#미디어와-검증)과 [HAProxy 전달 경로](../infra/haproxy/README.md#요청-경로)를 확인하세요.
2. [원본 조사와 복사](#조사와-복사) 후 쓰기를 막고 [최종 동기화와 전환](#최종-동기화와-전환)의 전수 검증 기준을 충족하는지 확인하세요.
3. 오류가 발생하면 [중단과 복구](#중단과-복구)에서 쓰기 재개 여부에 맞는 절차를 따르세요. 쓰기가 재개됐다면 기존 로컬 복사본과 최신 객체의 차이를 먼저 조사하세요.

## 버전과 동작

기본값은 `STORAGE_BACKEND=local`입니다. 코드 배포와 저장소 전환은 별도 단계입니다. 배포 직전에 실제 두 슬롯과 아래 경로를 다시 대조하세요.

- SNS와 광고주는 기존 검증과 변환을 거쳐 WebP 상세본과 `_t480.webp`를 저장합니다. 게시물과 광고는 `posts/`, 프로필은 `profiles/<회원 번호>/`를 씁니다. 광고는 기존 게시물 사진을 공유할 수도 있습니다. 관리자와 광고주가 소재를 바꾸거나 SNS에서 프로필·글을 지우면 다른 참조를 확인하고 커밋한 뒤 정리합니다. 두 번째 파일이나 DB 기록 실패 시 새로 저장한 파일만 보상 삭제합니다.
- `tmi.media_assets.storage_key`가 객체 키입니다. `posts/2026/12/a.webp`의 URL은 `/media/posts/2026/12/a.webp`입니다. 버킷명, URL과 선행 슬래시는 DB에 쓰지 않습니다. 샘플·외부 광고 URL은 복사 대상에서 제외합니다. 기존 게시물 영상은 그대로 읽습니다. 게시물 영상 업로드와 재인코딩은 지원 범위 밖입니다.
- `local`에서는 기존 NFS와 Nginx를 사용합니다. 로컬 개발에서만 `MEDIA_SERVE_LOCAL=1`로 StaticFiles를 쓸 수 있습니다. `s3`에서는 세 앱의 StaticFiles가 꺼지고 SNS가 공개 URL의 키 형식, MIME, 소유자, 상태, 게시물·프로필·광고 관계를 확인합니다. 숨김·삭제 글 사진은 홍보용으로 공유 중이어도 공개하지 않습니다. **첨부 전 uploaded 이미지의 미리보기는 기존처럼 URL을 아는 사람이 볼 수 있습니다.** 미리보기 링크를 공유하지 않습니다. 자동 만료 배치는 포함하지 않았습니다.
- 목록에서 S3를 조회하지 않습니다. 썸네일 URL을 요청할 때 파생본이 없다는 응답에만 상세본을 읽습니다. 403·시간 초과는 503입니다. 직접 GET은 보통 HEAD 한 번과 GET 한 번, HEAD는 본문 없이 메타데이터만 읽습니다. 한 구간만 지원하며 64 KiB 단위로 전송합니다.
- 채팅 WebP와 MP4는 `chat/` 아래에 한 벌만 둡니다. `/api/rooms/{room_id}/messages/{message_id}/attachment`에서 GET·HEAD·Range 모두 참여, 메시지, 차단, 삭제를 검사합니다. `/media/chat/`은 차단합니다. 응답에는 `private, no-store`와 `nosniff`를 적용합니다. 재시도할 때 같은 `client_request_id`를 사용합니다.

## 앱과 이관 계정 준비

세 서비스는 Jenkins가 개별 백엔드 패키지만 설치해도 실행돼야 합니다. 각 패키지의 `core/s3.py`와 `requirements.txt`에 같은 계약을 두며 교차 테스트에서 사본 일치를 확인합니다. `boto3==1.42.50`은 SigV4 서명, 조건부 PUT, 부분 GET, 스트림과 재시도를 제공합니다. `botocore`·`s3transfer` 등 전이 의존성이 추가됩니다. 동기 호출은 FastAPI 동기 라우트 또는 작업 스레드에서 실행합니다. path-style, 연결 3초, 읽기 10초, 최초 포함 최대 3회입니다. 별도 로컬 대체 쓰기는 없습니다.

| 설정 | 운영 입력 |
| --- | --- |
| `STORAGE_BACKEND` | 초기 `local`, 전환할 때만 세 서비스 모두 `s3` |
| `S3_ENDPOINT_URL` | 두 API 노드와 이관 호스트에서 도달하는 내부 HTTPS S3 API 주소. 경로, 키, 쿼리, 콘솔 9001 금지 |
| `S3_BUCKET`, `S3_REGION` | `tmi-media`, 서버 리전 확인 후 입력. 기본 리전 `us-east-1` |
| `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | 각 프로세스 전용 계정. 비밀 저장소에서 주입합니다. 루트 계정, CLI 인자, 브라우저, 셸 이력과 로그에 넣지 않는다 |
| `S3_CA_BUNDLE` | 사설 CA 사용 시 각 프로세스에서 읽을 수 있는 PEM 경로. 생략 시 기본 신뢰 체인 |
| `MEDIA_URL_PREFIX`, `MEDIA_SERVE_LOCAL` | `/media/`, 운영 `0`. 키 템플릿은 서비스별 예시 유지 |
| `MEDIA_ROOT`, `CHAT_MEDIA_ROOT` | 실제 두 원본 마운트. 복구용으로도 기록. 서로 포함되면 안 된다 |

버킷은 비공개로 두고 익명 읽기와 목록을 차단합니다. 앱에 버킷 생성·정책 변경·전체 목록 권한을 주지 않습니다. 각 작업에 필요한 객체 권한을 해당 접두사로 한정합니다.

| 주체 | 권한 |
| --- | --- |
| SNS | `posts/*`, `profiles/*`, `chat/*`에서 GetObject, PutObject, DeleteObject |
| 광고주 | `posts/*`에서 PutObject, DeleteObject. 기존 프로필 키 연결을 허용하는 환경은 교체 시 필요한 범위만 별도 검토 |
| 관리자 | 소재 교체에 필요한 `posts/*`의 DeleteObject. 레거시 프로필 소재는 해당 접두사 사용 여부 확인 |
| 사전·최종 복사 | 세 접두사 GetObject, PutObject. 삭제 권한 없음 |
| 검증·복구 원본 조회 | 세 접두사 GetObject. 별도 DB 읽기 계정에 목록 SQL의 테이블 SELECT만 허용 |

없는 키의 GET이 NoSuchKey, HEAD가 404인지 최소 권한으로 확인합니다. 권한 정책상 403으로만 보이면 전환을 멈추고 누락 판별에 필요한 정책을 검토합니다. 목록 권한이 필요한 구현은 노출 범위를 검토한 뒤 별도 승인합니다.

## Jenkins 배포와 설정 분리

[설치 스크립트](../infra/jenkins/install_backend.sh)는 앱 디렉터리의 `.env`를 배포하지 않습니다. 관리자·광고주 유닛과 추가 설정 디렉터리는 SNS 유닛에서 복사합니다. SNS 전용 키를 공통 유닛에 직접 넣거나 관리자·광고주의 추가 설정 디렉터리에만 저장하지 않습니다.

- 기존 NFS를 유지한 채 먼저 세 앱을 `local`로 배포합니다. Jenkins의 `/api/health`와 OpenAPI 확인에는 S3 요청이 포함되지 않습니다.
- S3로 전환하기 전 두 슬롯에 서비스별 환경 파일을 준비합니다. 공통 systemd 설정에서 `EnvironmentFile=/etc/tmi/%p-media.env`를 쓰면 유닛 이름에 따라 `sns-fastapi-media.env`, `tmi-admin-media.env`, `tmi-advertiser-media.env`를 따로 읽습니다. 세 파일은 배포 경로 밖에서 루트만 읽도록 관리합니다. 실제 인증값은 로그와 저장소에 포함하지 않습니다.
- [슬롯 전환 스크립트](../infra/jenkins/switch_haproxy.py)는 활성 서버를 변경합니다. 미디어 경로 설정은 자동으로 바뀌지 않습니다. 아래 전환 절차에서 두 Nginx와 HAProxy 설정을 별도로 적용하고 외부 경로를 검증합니다.

## 용량과 연결 사전 점검

MinIO VM에서 다음을 확인합니다. `/data`가 별도 볼륨으로 마운트됐는지, 재부팅 후에도 자동 마운트되도록 설정됐는지 확인합니다. `df` 가용 바이트와 실제 버킷 할당 한도에서 기존 사용량, 버전 보관과 추가 유입, 임시 공간과 운영 여유분을 고려합니다. 단일 디스크의 실측 여유가 검증된 복사 총량을 감당할 수 없으면 중단합니다.

```bash
findmnt --verify
findmnt -M /data
df -B1 /data
ss -lnt '( sport = :9000 or sport = :9001 )'
```

다른 VM의 `127.0.0.1:9000`으로는 연결할 수 없습니다. 사설 주소와 인증서 SAN 일치, 내부 TLS, API 포트의 허용 호스트 제한, 콘솔의 외부 차단을 확인합니다. 양쪽 API 노드와 이관 호스트에서 각각 실행합니다.

```bash
ca=()
if test -n "${S3_CA_BUNDLE:-}"; then ca=(--cacert "$S3_CA_BUNDLE"); fi
curl --proto '=https' -fsSI --connect-timeout 3 --max-time 8 "${ca[@]}" \
  "${S3_ENDPOINT_URL:?}/minio/health/live"
for root in "${MEDIA_ROOT:?}" "${CHAT_MEDIA_ROOT:?}"; do
  findmnt -T "$root" -o TARGET,SOURCE,FSTYPE
  du -sb -- "$root"
done
```

헬스 성공 후 **별도 실습 버킷**에서 정책을 동일하게 맞춰 앱별 허용 작업과 금지 작업, HEAD, 부분 GET, 삭제를 확인합니다. 같은 키에 서로 다른 합성 바이트를 `If-None-Match: *`로 두 번 PUT하여 두 번째가 412이고 최초 내용이 유지되는지 확인합니다. 아래 격리 통합 테스트는 이 조건을 검사합니다. 운영 버전과 게이트웨이에서 조건을 무시하면 온라인 복사를 중단합니다. 대안은 모든 대상 쓰기를 차단하고 한 계정과 단일 프로세스만 허용한 뒤 독점 상태, 키별 사전 GET과 사후 해시 대조를 확인하는 별도 승인 작업입니다. CLI에는 강제 덮어쓰기 옵션이 없으며 조건부 PUT 자체를 거부하는 서버에서는 복사하지 못합니다. 실제 버킷의 익명 차단과 앱별 정책도 운영자가 별도 확인합니다.

## 조사와 복사

저장소 루트의 Bash에서 실행합니다. `python`은 서비스 의존성을 설치한 가상환경을 가리킵니다. `DB_READ_CNF`는 읽기 전용 계정의 보호된 MariaDB 옵션 파일 경로입니다. `RUN`은 소스 트리와 Git 밖의 새 디렉터리로 둡니다. 접근을 제한하고 결과를 별도 보안 저장소에 보관합니다. 아래 함수는 단계마다 새로운 보고서를 요구합니다.

```bash
set -euo pipefail
umask 077
RUN=$(mktemp -d /var/tmp/tmi-media.XXXXXXXX)
sources=(--source "${MEDIA_ROOT:?}" "${CHAT_MEDIA_ROOT:?}")
# 두 번째 서버의 읽기 전용 마운트가 별도 원본이면 다음 줄도 사용한다.
# sources+=(--source "${MEDIA_ROOT_2:?}" "${CHAT_MEDIA_ROOT_2:?}")
export_inventory() {
  mariadb --defaults-extra-file="${DB_READ_CNF:?}" --batch --raw --default-character-set=utf8mb4 \
    < scripts/media_inventory.sql > "$RUN/$1.tsv"
}
media_run() {
  python scripts/migrate_media.py "${sources[@]}" --inventory "$RUN/$1.tsv" \
    --report "$RUN/$1-$2.jsonl" "--$2" "${@:3}"
}
export_inventory pre
media_run pre dry-run
```

예를 들어 `CHAT_MEDIA_ROOT=/srv/tmi/chat-media`라면 실제 원본은 `/srv/tmi/chat-media/chat/c.webp`입니다. 같은 NFS 공유본은 한 번 지정합니다. 여러 경로를 넣어도 같은 루트 장치·inode는 한 번만 읽고, 키가 같은 별도 서버 파일은 크기와 SHA-256을 비교합니다. 심볼릭 링크, 비정상 파일, 중첩 루트를 허용하지 않습니다. 원본은 신뢰하는 읽기 전용 마운트로 제공합니다.

- `--dry-run`은 기본값입니다. 대상과 DB에 접속하지 않고 TSV와 파일을 읽어 보고서만 만듭니다. `source_files`와 `source_bytes`는 복사 가능한 고유 파일 기준입니다. `states`는 DB 행 단위, `counts`는 파생본을 포함한 처리 결과입니다.
- `post/profile/ad/chat`, 복원용 `hidden`, 작성 중 `pending`을 조사·복사합니다. `deleted/failed/detached`와 `orphan`은 복사하지 않습니다. `processing`은 완료 후 다시 조사합니다. `missing_thumb`는 기존 상세본으로 대체되는지 확인합니다. 대상에만 썸네일이 남아 있다면 충돌입니다. 미등록 형식의 이름은 보고서에 지문만 씁니다.
- 종료 0은 검사 완료, 1은 필수 누락·처리 중·충돌·무결성·접근 등 항목 오류, 2는 설정·입출력·목록 오류입니다. 중단되면 결과 파일을 보존하고 새 이름으로 재실행합니다. 상태에 관계없이 최신 원본과 대상을 다시 읽습니다. 중간 결과를 성공 증거로 재사용하지 않습니다. 같은 키의 크기·SHA-256·MIME이 모두 같으면 건너뜁니다. 다른 내용은 덮어쓰지 않습니다. ETag에 의존하지 않습니다. 단일 PUT을 사용하므로 대용량 파일은 대상의 단일 요청 한도를 확인합니다.
- 전체 키와 메타데이터 목록은 메모리에 두지만 파일은 스트림으로 읽습니다. `--verify`는 대상 전체를 다시 읽으므로 사전에 처리 시간과 쓰기 중지 시간을 측정합니다.

조사 결과와 여유 공간, 권한을 확인한 뒤 기존 서비스의 쓰기를 유지하며 사전 복사합니다. 복사 명령에는 주소와 버킷을 명시합니다. 접근 키는 환경으로만 전달합니다.

```bash
target=(--endpoint "${S3_ENDPOINT_URL:?}" --bucket "${S3_BUCKET:?}")
media_run pre apply "${target[@]}"
media_run pre verify "${target[@]}"
```

## 최종 동기화와 전환

1. 두 API 노드의 SNS·광고주·관리자에서 미디어 업로드, 첨부 연결, 교체, 삭제, 관련 배치와 관리 작업을 정지합니다. 글·프로필·채팅·광고 변경을 통한 간접 쓰기도 포함합니다. 기존 요청·큐·DB 트랜잭션 종료를 확인합니다. 자동 전환과 배포를 일시 보류합니다. 정지 제어는 운영자가 수행합니다.
2. 새 목록을 뽑아 사전 목록과 대조합니다. 아래는 같은 Bash 세션에서 `jq`로 실제 바이트 해시와 키 차집합을 구하는 예입니다. 삭제·비활성화된 키는 남은 객체를 임의로 지우지 말고 접근 차단 여부를 검사합니다. 이전에 실패한 실행과 별도 입력 경로가 있으면 그 보고서와도 대조합니다. 버킷에 선존재한 객체는 별도 감사 계정으로 목록을 받아 최종 유효 목록과 대조합니다. CLI는 접두사 전체를 나열하지 않습니다.

```bash
export_inventory final
media_run final dry-run
for phase in pre final; do
  jq -r 'select(.status=="planned") | [.key,.sha256,.mime,.state] | @tsv' \
    "$RUN/$phase-dry-run.jsonl" | LC_ALL=C sort > "$RUN/$phase.files"
  cut -f1 "$RUN/$phase.files" > "$RUN/$phase.keys"
done
LC_ALL=C comm -23 "$RUN/pre.keys" "$RUN/final.keys" > "$RUN/removed.keys"
LC_ALL=C comm -13 "$RUN/pre.keys" "$RUN/final.keys" > "$RUN/added.keys"
diff -u "$RUN/pre.files" "$RUN/final.files" > "$RUN/changes.diff" || test "$?" = 1
wc -l "$RUN/"*.keys
```

3. 차이를 검토하고 미해결 충돌이 없을 때 복사와 전수 검증을 실행합니다. 종료 코드와 두 보고서를 보관합니다. 필수 누락, 대상 누락, 미해결 충돌, 바이트·해시·MIME 불일치, 처리 중, 권한·연결 오류가 모두 0이어야 합니다. 누락 파생본은 상세본 대체를 검증하고, 고아·분리·실패 파일은 운영자가 보존 여부를 판정합니다.

```bash
media_run final apply "${target[@]}"
media_run final verify "${target[@]}"
```

4. 설정 백업과 통계에서 현재 활성·대기 슬롯을 기록합니다. 먼저 대기 슬롯의 세 앱에 같은 버전과 S3 설정을 적용합니다. 두 API 노드에서 개별 읽기와 권한을 확인합니다. 구버전 로컬 쓰기 경로를 정지·격리한 채 세 풀의 활성 슬롯을 일치시킵니다. 기존 슬롯에도 같은 버전과 설정을 준비합니다. 혼용 구간에는 미디어 요청을 잠시 막고 양쪽이 준비될 때까지 자동 복귀를 허용하지 않습니다.
5. 두 Nginx의 `nginx -T`로 실제 80 기본 사이트와 8080·8081·8082의 include를 확인합니다. 기존에 빠져 있던 [광고주 vhost](../infra/nginx/sites-available/tmi-advertiser.conf.example)에도 공통 include를 적용합니다. 모든 `/etc/nginx/snippets/tmi-media.conf`를 [S3 차단 예제](../infra/nginx/snippets/tmi-media-s3.conf.example)로 교체해 구 alias와 SPA 우회를 차단합니다. `nginx -t` 후 승인된 절차로 reload합니다. 일반 사용자의 Nginx·FastAPI 포트 직접 접근은 네트워크에서도 차단합니다.
6. [HAProxy 예제](../infra/haproxy/haproxy.cfg.example)의 `#S3# `로 시작하는 규칙만 활성화합니다. 실제 적용본의 기존 활성 서버·인증서·호스트 설정을 유지합니다. 예시로 **렌더링을 마친** 후보 파일에서 아래처럼 생성합니다. `haproxy -c` 이후 변경점 확인과 승인 절차를 거쳐 적용합니다. 대기 슬롯의 상태까지 확인합니다.

```bash
sed 's/#S3# //' "${RENDERED_HAPROXY_CFG:?}" > "$RUN/haproxy-s3.cfg"
haproxy -c -f "$RUN/haproxy-s3.cfg"
```

7. 세 호스트의 `/media/`만 호스트별 Nginx 분기보다 앞에서 `fastapi-server`로 갑니다. 쿠키와 Authorization, Proxy-Authorization은 여기서 제거합니다. `/api/`, 웹소켓과 화면 경로는 유지합니다. 기존 이미지와 영상을 사용해 아래를 검사합니다. 영상의 첫 네 바이트와 원본을 비교합니다. 잘못된 단일 범위와 다중 범위는 416, `Content-Range: bytes */전체크기`여야 합니다.

```bash
for host in "${SNS_HOST:?}" "${ADMIN_HOST:?}" "${ADS_HOST:?}"; do
  curl -fsSI "https://$host/media/${PHOTO_KEY:?}"
  curl -fsS -D "$RUN/$host.headers" --range 0-3 \
    "https://$host/media/${VIDEO_KEY:?}" -o "$RUN/$host.part"
  grep -Ei '^HTTP/[^ ]+ 206|^content-(type|length|range):|^accept-ranges:' "$RUN/$host.headers"
  test "$(wc -c < "$RUN/$host.part")" -eq 4
  head -c 4 "$MEDIA_ROOT/$VIDEO_KEY" | cmp - "$RUN/$host.part"
  test "$(curl -sS -o /dev/null -w '%{http_code}' "https://$host/media/chat/probe.mp4")" = 404
done
```

8. 양쪽 Nginx에 Host를 지정해 80과 서비스 포트에 직접 보낸 미디어 요청은 모두 404여야 합니다. 세 도메인의 정상 응답은 HTML이 아닌 원래의 MIME이어야 합니다. 미등록 호스트, 삭제·숨김 글, 제거된 썸네일, 경로 변조, 채팅 우회와 타인·차단·삭제 메시지 접근을 거부하는지 확인합니다. 본인 방의 사진과 영상 GET·HEAD·Range, 피드, 광고, 프로필, 작성 중 미리보기와 웹소켓도 확인합니다.
9. 쓰기 재개 전까지는 격리 실습 환경에서 신규 업로드·교체·삭제를 검증합니다. 운영에서 첫 제한 쓰기를 허용한 시점부터 아래의 **재개 후 복구**를 적용합니다. 제한된 계정으로 새 글, 프로필, 광고, 채팅과 삭제를 확인하고 전체 쓰기를 엽니다. 4xx·5xx, 206·416 비율, 응답 시간, 연결·작업 스레드 사용량, 남은 공간과 삭제 재시도 기록을 관찰합니다.

## 중단과 복구

용량·TLS·권한·무결성 조건 미달, 무단 노출, 구버전 쓰기, 경로별 MIME 오류, 심각한 지연이나 5xx가 있으면 진행을 중단합니다. 삭제 실패는 로그의 `미디어 삭제 재시도`와 객체 키로 추적합니다. 쓰기 응답 유실 등 결과가 모호하면 별도 감사 목록과 DB를 대조합니다. 상세본과 파생본, 공유 광고, 프로필, 메시지의 현재 참조와 작업 상태를 다시 확인한 뒤 승인된 정리 절차만 사용합니다. 재시도 배치와 자동 삭제 기능은 없습니다.

- **쓰기 재개 전**에는 쓰기 차단을 유지한 채 두 슬롯의 환경을 `local`로 돌리고 기존 마운트와 DB를 대조합니다. 삭제·숨김·고아 파일이 기존 alias로 보일 수 있으면 먼저 유효한 공개 파일만 별도 경로에 구성합니다. 두 Nginx에 [로컬 설정](../infra/nginx/snippets/tmi-media.conf.example)을 복구하고 HAProxy의 S3 규칙을 비활성화합니다. 세 호스트와 채팅 권한, 삭제 URL 404를 확인한 뒤 쓰기를 재개합니다.
- **쓰기 재개 후**에는 다시 변경을 막고 진행 중 작업을 비웁니다. 최신 TSV와 전환 시의 검증 목록, 변경·삭제 기록, 대상 감사 목록을 대조합니다. 읽기 전용 S3 계정과 검증된 별도 복구 도구로 유효한 최신 키와 존재하는 파생본만 빈 복구 디렉터리에 역복사합니다. 채팅은 별도 비공개 루트, 숨김 파일은 비공개 보관 경로로 분리합니다. 이전 로컬 폴더 위에 덮어쓰지 않습니다. 격리된 전체 복구본을 `--source`에 넣고 새 목록으로 `--verify`해 S3와 크기·해시·MIME을 대조합니다. 공개용 마운트는 그중 공개 가능한 파일만 노출합니다. 숨김 해제 절차도 점검합니다. S3의 새 파일을 읽거나 검증할 수 없다면 쓰기 차단을 유지합니다. 검증 후 마운트, 두 슬롯, Nginx와 HAProxy를 복구하고 삭제 URL·직접 접근·권한을 다시 시험합니다. 이관 CLI에는 역복사·삭제 동기화 옵션이 없습니다.

## 격리 검증 재현

서비스별 요구 사항은 `tests/backend/requirements.txt`에도 연결됩니다. 새 가상환경에서 실행하고 프론트엔드는 각 디렉터리에서 `npm ci`를 완료합니다. `TMI_TEST_MINIO_BIN`에는 로컬 MinIO 실행 파일의 절대 경로만 지정합니다. 테스트가 루프백 임시 포트, 난수 계정, 임시 디렉터리와 임시 버킷을 사용하고 프로세스를 종료합니다. 실행 파일을 생략하면 실제 MinIO 테스트 두 건은 건너뜁니다.

```bash
python -m pip install -r tests/backend/requirements.txt
python -m pip check
export TMI_TEST_MINIO_BIN="${LOCAL_MINIO_BINARY:?}"
python -m ruff check scripts/migrate_media.py
python -m ruff format --check scripts/migrate_media.py
python scripts/verify.py
bash infra/haproxy/check-config.sh
```

## 2026-12-28 로컬 검증 기록

`origin/develop 69cad2c` 기반의 `feat/minio-media`에서 확인했습니다. 실제 서비스, 공유 DB, 학원 VM과 `tmi-media`에는 접속하지 않았습니다.

| 범위 | 결과 |
| --- | --- |
| `python scripts/verify.py` | 백엔드 pytest 817건 통과, 건너뜀 0건. SQLite 날짜 변환·SQLAlchemy 지원 중단 예고와 대형 이미지 검사 경고 2,371건. Ruff 검사·포맷 통과 |
| 프론트엔드와 저장소 | Node 24에서 SNS 119건, 관리자 33건, 광고주 16건 통과. 각 lint와 build, 팀 스킬 검사, 릴리스 스크립트 19건 통과 |
| 실제 격리 MinIO | 소스 리비전 `07c3a429bfed`로 빌드했습니다. 위 pytest에 포함된 2건에서 실제 조건부 쓰기 412, WebP, 파생본 대체, 채팅 MP4 구간 전송, 삭제, 이관·재실행·검증·충돌을 확인했습니다. 권한 실패·시간 초과·DB 오류·전송 중단은 모의 테스트로 검사했다 |
| `bash infra/haproxy/check-config.sh` | HAProxy 두 모드 검사와 합성 upstream을 사용한 테스트 도메인 3개의 HTTPS WebP 200, MP4 206 및 헤더 제거 통과. Nginx 두 기본 사이트의 80·8080·8081·8082 직접 접근 정책 통과 |
| 추가 로컬 실험 | 별도 루프백 검사에서 세 Vite → SNS Uvicorn → 격리 MinIO 경로 모두 WebP 200, 영상 처음 4바이트 206, 공개 chat 404. 네트워크 없는 MariaDB 10.11.14에서 설치 SQL과 목록 SQL의 게시물·작성 중·삭제 분류 확인 |
| 패키지와 설정 | 교차 가상환경 `pip check`, CLI Ruff 검사·포맷, Compose 두 모드의 7개 서비스 설정 렌더링 및 프론트엔드 자격 증명 제외, `git diff --check` 통과 |

실제 운영 호스트·TLS·IAM·남은 용량·이관 시간·부하·슬롯 전환·역복구는 검증하지 않았습니다. 로컬 라우팅 실험과 격리 MinIO 검사는 별도로 수행했습니다. 운영자 점검을 마칠 때까지 전환을 보류합니다.
