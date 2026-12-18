---
name: frontend-design
description: "PRO_3 Vue 3 화면, 입력 폼, 반응형 레이아웃과 접근성을 구현하거나 검토할 때 사용한다."
---

# frontend-design

1. frontend/src/App.vue와 views에서 진입 화면과 사용자 행동을 확인한다. 기존 컴포넌트와 스타일을 재사용한다. Composition API와 script setup을 유지한다.
2. 페이지 제목은 frontend/index.html과 화면의 h1을 함께 검토한다. 한 화면에서 우선 행동을 분명히 하고 버튼·레이블·포커스 순서를 맞춘다.
3. HTTP 호출은 src/api로 모은다. 기존 /api 상대 경로와 오류 응답 형식을 확인한다. 로딩, 빈 데이터, 실패, 성공 상태를 분리하고 중복 제출을 막는다. 저장 실패 시 입력값을 보존한다.
4. frontend에서 Node.js 24와 잠금 파일을 확인한다. 최초 설치에는 npm ci, 검증에는 npm run lint, npm test, npm run build를 사용한다. 화면은 views/<도메인>/, 관제 화면은 views/admin/에 둔다. 모바일과 데스크톱에서 잘림, 키보드 탐색, 오류 안내와 재시도 동작을 점검한다.
5. 빌드와 브라우저 확인을 구분해 보고한다. 실제 화면을 보지 못했다면 미검증으로 남긴다.

개인 frontend-design의 PRO_3 맞춤 개정판이다. 동봉한 LICENSE.txt를 유지한다.
