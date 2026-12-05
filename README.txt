Study World 업데이트 파일

포함 내용
- 기존 Supabase(PostgreSQL) 로그인/프로필/출석/친구/랭킹 기능 유지
- question_bank.py: 제공된 초등 1학년~고등 3학년 및 수능 연습 문제은행
- 앱에 '📚 제공 문제은행' 탭 추가: 학교급/학년/과목 선택, 정답과 해설 표시

설치 방법
1. 기존 Study World 프로젝트 폴더를 먼저 복사해 백업하세요.
2. ZIP 안의 app.py와 question_bank.py를 기존 app.py가 있는 폴더에 복사하고 덮어쓰기 하세요.
3. requirements.txt는 기존 파일을 유지하세요. (streamlit, psycopg[binary] 필요)
4. .streamlit/secrets.toml과 DATABASE_URL은 기존 것을 그대로 유지하세요. 비밀번호/접속 주소를 공개 저장소에 올리지 마세요.
5. 실행: python -m streamlit run app.py

중요
- 기존 데이터베이스 파일이나 Supabase 데이터는 변경하지 않습니다.
- 사용자가 제공한 수능 수학 문항은 조건과 해설에 모순이 있어 정답을 임의로 확정하지 않고 '수정 필요'로 표시했습니다.
- 이 버전의 제공 문제은행은 별도 탐색 탭으로 추가됩니다. 기존 '문제 풀기' 탭의 랜덤 퀴즈 로직은 유지됩니다.
