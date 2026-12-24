from app.factory import create_app

# 통합 검사와 기존 단일 서버 구성에 사용하는 진입점.
app = create_app("combined")
