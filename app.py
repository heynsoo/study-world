import streamlit as st
import random
import psycopg
import re
import hashlib
import secrets
from question_bank import QUESTION_BANK, STUDY_QUESTIONS
from datetime import date, timedelta


def db_connect():
    """Supabase PostgreSQL connection."""
    return psycopg.connect(st.secrets["DATABASE_URL"])


def db_execute(conn, sql, params=()):
    """Adapt this app's SQLite-style placeholders to PostgreSQL."""
    ignore_insert = "INSERT OR IGNORE INTO" in sql.upper()
    if ignore_insert:
        sql = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", sql, flags=re.IGNORECASE)
        sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    sql = sql.replace("?", "%s")
    return conn.execute(sql, params)


def password_digest(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000
    ).hex()

def create_account(username, password):
    conn = db_connect()
    salt = secrets.token_hex(16)
    digest = password_digest(password, salt)
    try:
        db_execute(conn, 
            "INSERT INTO users (username, salt, password_hash) VALUES (?, ?, ?)",
            (username, salt, digest)
        )
        conn.commit()
        return True, "가입이 완료됐어요! 로그인해 주세요."
    except psycopg.IntegrityError:
        return False, "이미 사용 중인 닉네임이에요."
    finally:
        conn.close()

def verify_login(username, password):
    conn = db_connect()
    row = db_execute(conn, 
        "SELECT salt, password_hash FROM users WHERE username = ?", (username,)
    ).fetchone()
    conn.close()
    if not row:
        return False
    return secrets.compare_digest(password_digest(password, row[0]), row[1])

def load_profile(username):
    conn = db_connect()
    row = db_execute(conn, """
        SELECT points, xp, answered, correct, character, character_name, owned, equipped
        FROM users WHERE username = ?
    """, (username,)).fetchone()
    conn.close()
    if row:
        keys = ["points", "xp", "answered", "correct", "character",
                "character_name", "owned", "equipped"]
        for key, value in zip(keys, row):
            st.session_state[key] = value.split("|") if key == "owned" and value else ([] if key == "owned" else value)

def save_profile():
    username = st.session_state.get("current_user")
    if not username:
        return
    owned = "|".join(st.session_state.get("owned", []))
    conn = db_connect()
    db_execute(conn, """
        UPDATE users SET points=?, xp=?, answered=?, correct=?, character=?,
        character_name=?, owned=?, equipped=? WHERE username=?
    """, (
        st.session_state.points, st.session_state.xp,
        st.session_state.answered, st.session_state.correct,
        st.session_state.character, st.session_state.character_name,
        owned, st.session_state.equipped, username
    ))
    conn.commit()
    conn.close()



def claim_daily_attendance(username):
    """하루 한 번 출석 보상: 20P + 20XP."""
    today = date.today().isoformat()
    conn = db_connect()
    try:
        cur = db_execute(conn, 
            "INSERT OR IGNORE INTO attendance (username, attendance_date) VALUES (?, ?)",
            (username, today)
        )
        if cur.rowcount == 1:
            db_execute(conn, 
                "UPDATE users SET points = points + 20, xp = xp + 20 WHERE username = ?",
                (username,)
            )
            conn.commit()
            return True
        conn.commit()
        return False
    finally:
        conn.close()

def attendance_count(username):
    conn = db_connect()
    count = db_execute(conn, 
        "SELECT COUNT(*) FROM attendance WHERE username = ?", (username,)
    ).fetchone()[0]
    conn.close()
    return count

def send_friend_request(sender, receiver):
    receiver = receiver.strip()
    if not receiver:
        return False, "친구 닉네임을 입력해 주세요."
    if sender == receiver:
        return False, "자기 자신에게 친구 신청을 보낼 수 없어요."
    conn = db_connect()
    exists = db_execute(conn, 
        "SELECT 1 FROM users WHERE username = ?", (receiver,)
    ).fetchone()
    if not exists:
        conn.close()
        return False, "해당 닉네임의 계정을 찾을 수 없어요."
    a, b = sorted([sender, receiver])
    already = db_execute(conn, 
        "SELECT 1 FROM friendships WHERE user_a=? AND user_b=?", (a, b)
    ).fetchone()
    if already:
        conn.close()
        return False, "이미 친구인 사용자예요."
    pending = db_execute(conn, 
        "SELECT 1 FROM friend_requests WHERE sender=? AND receiver=?",
        (sender, receiver)
    ).fetchone()
    if pending:
        conn.close()
        return False, "이미 친구 신청을 보냈어요."
    reverse = db_execute(conn, 
        "SELECT 1 FROM friend_requests WHERE sender=? AND receiver=?",
        (receiver, sender)
    ).fetchone()
    if reverse:
        db_execute(conn, 
            "DELETE FROM friend_requests WHERE sender=? AND receiver=?",
            (receiver, sender)
        )
        db_execute(conn, 
            "INSERT OR IGNORE INTO friendships (user_a, user_b) VALUES (?, ?)", (a, b)
        )
        conn.commit()
        conn.close()
        return True, "서로 친구 신청을 보내서 친구가 되었어요!"
    db_execute(conn, 
        "INSERT INTO friend_requests (sender, receiver) VALUES (?, ?)",
        (sender, receiver)
    )
    conn.commit()
    conn.close()
    return True, "친구 신청을 보냈어요!"

def get_friend_requests(username):
    conn = db_connect()
    rows = db_execute(conn, 
        "SELECT sender FROM friend_requests WHERE receiver=? ORDER BY created_at",
        (username,)
    ).fetchall()
    conn.close()
    return [r[0] for r in rows]

def respond_friend_request(username, sender, accept):
    conn = db_connect()
    exists = db_execute(conn, 
        "SELECT 1 FROM friend_requests WHERE sender=? AND receiver=?",
        (sender, username)
    ).fetchone()
    if not exists:
        conn.close()
        return False
    db_execute(conn, 
        "DELETE FROM friend_requests WHERE sender=? AND receiver=?",
        (sender, username)
    )
    if accept:
        a, b = sorted([username, sender])
        db_execute(conn, 
            "INSERT OR IGNORE INTO friendships (user_a, user_b) VALUES (?, ?)", (a, b)
        )
    conn.commit()
    conn.close()
    return True

def get_friends(username):
    conn = db_connect()
    rows = db_execute(conn, """
        SELECT CASE WHEN user_a=? THEN user_b ELSE user_a END AS friend
        FROM friendships WHERE user_a=? OR user_b=?
        ORDER BY friend
    """, (username, username, username)).fetchall()
    conn.close()
    return [r[0] for r in rows]

def remove_friend(username, friend):
    a, b = sorted([username, friend])
    conn = db_connect()
    db_execute(conn, 
        "DELETE FROM friendships WHERE user_a=? AND user_b=?", (a, b)
    )
    conn.commit()
    conn.close()

def get_friend_leaderboard(username):
    friends = get_friends(username)
    names = [username] + friends
    conn = db_connect()
    placeholders = ",".join("?" for _ in names)
    rows = db_execute(conn, f"""
        SELECT username, xp, correct, points FROM users
        WHERE username IN ({placeholders})
        ORDER BY xp DESC, correct DESC
    """, names).fetchall()
    conn.close()
    return rows

ACHIEVEMENTS = {
    "first_answer": {"title": "첫걸음", "description": "문제를 처음으로 풀기", "emoji": "📖", "check": lambda p: p["answered"] >= 1},
    "ten_answers": {"title": "공부 습관", "description": "문제 10개 풀기", "emoji": "✏️", "check": lambda p: p["answered"] >= 10},
    "first_correct": {"title": "정답 발견", "description": "첫 정답 맞히기", "emoji": "🎯", "check": lambda p: p["correct"] >= 1},
    "ten_correct": {"title": "실력 쑥쑥", "description": "정답 10개 맞히기", "emoji": "🌟", "check": lambda p: p["correct"] >= 10},
    "level_five": {"title": "레벨 5 달성", "description": "레벨 5에 도달하기", "emoji": "🏅", "check": lambda p: level_from_xp(p["xp"]) >= 5},
    "first_friend": {"title": "친구 만들기", "description": "친구 1명 만들기", "emoji": "🤝", "check": lambda p: p["friends"] >= 1},
}

def get_attendance_streak(username):
    conn = db_connect()
    rows = db_execute(conn, 
        "SELECT attendance_date FROM attendance WHERE username=? ORDER BY attendance_date DESC",
        (username,)
    ).fetchall()
    conn.close()
    dates = {date.fromisoformat(row[0]) for row in rows}
    today = date.today()
    # 오늘 아직 로그인하지 않았다면 어제까지의 연속 기록을 보여 줍니다.
    cursor = today if today in dates else today - timedelta(days=1)
    streak = 0
    while cursor in dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak

def claim_streak_bonus(username):
    """3일 연속 +30P/XP, 7일 연속 +100P/XP. 같은 날짜 중복 지급 방지."""
    streak = get_attendance_streak(username)
    if streak not in (3, 7):
        return None
    today = date.today().isoformat()
    bonus = 30 if streak == 3 else 100
    conn = db_connect()
    cur = db_execute(conn, 
        "INSERT OR IGNORE INTO streak_rewards (username, reward_date, streak_days) VALUES (?, ?, ?)",
        (username, today, streak)
    )
    if cur.rowcount == 1:
        db_execute(conn, "UPDATE users SET points=points+?, xp=xp+? WHERE username=?", (bonus, bonus, username))
        conn.commit()
        conn.close()
        return (streak, bonus)
    conn.close()
    return None

def get_unlocked_achievements(username):
    conn = db_connect()
    rows = db_execute(conn, "SELECT achievement_id FROM achievements WHERE username=?", (username,)).fetchall()
    conn.close()
    return {row[0] for row in rows}

def update_achievements(username):
    profile = {
        "answered": st.session_state.answered,
        "correct": st.session_state.correct,
        "xp": st.session_state.xp,
        "friends": len(get_friends(username)),
    }
    unlocked = get_unlocked_achievements(username)
    newly_unlocked = []
    conn = db_connect()
    for aid, info in ACHIEVEMENTS.items():
        if aid not in unlocked and info["check"](profile):
            cur = db_execute(conn, 
                "INSERT OR IGNORE INTO achievements (username, achievement_id) VALUES (?, ?)",
                (username, aid)
            )
            if cur.rowcount == 1:
                newly_unlocked.append(info["title"])
    conn.commit()
    conn.close()
    return newly_unlocked

def send_chat_message(sender, receiver, message):
    message = message.strip()
    if not message:
        return False, "메시지를 입력해 주세요."
    if len(message) > 500:
        return False, "메시지는 500자 이내로 입력해 주세요."
    a, b = sorted([sender, receiver])
    conn = db_connect()
    is_friend = db_execute(conn, 
        "SELECT 1 FROM friendships WHERE user_a=? AND user_b=?", (a, b)
    ).fetchone()
    if not is_friend:
        conn.close()
        return False, "친구에게만 메시지를 보낼 수 있어요."
    db_execute(conn, 
        "INSERT INTO chat_messages (sender, receiver, message) VALUES (?, ?, ?)",
        (sender, receiver, message)
    )
    conn.commit()
    conn.close()
    return True, "메시지를 보냈어요!"

def get_chat_messages(user_a, user_b, limit=100):
    conn = db_connect()
    rows = db_execute(conn, """
        SELECT sender, receiver, message, created_at FROM chat_messages
        WHERE (sender=? AND receiver=?) OR (sender=? AND receiver=?)
        ORDER BY id DESC LIMIT ?
    """, (user_a, user_b, user_b, user_a, limit)).fetchall()
    conn.close()
    return list(reversed(rows))

def get_leaderboard():
    conn = db_connect()
    rows = db_execute(conn, """
        SELECT username, points, xp, correct
        FROM users
        ORDER BY xp DESC, correct DESC, points DESC
        LIMIT 20
    """).fetchall()
    conn.close()
    return rows

st.set_page_config(page_title="스터디 월드", page_icon="🎮", layout="wide")

# ------------------------------------------------------------
# 스터디 월드: 초1~고3 공부 게임
# 학습 내용은 학년별 대표 주제 예시이며, 교과서/교육과정 전체를
# 그대로 수록한 것은 아닙니다. 문제는 직접 만든 예시 문항입니다.
# ------------------------------------------------------------

CURRICULUM = {
    "초등학교": {
        1: {
            "국어": ["글자와 낱말", "문장 읽고 쓰기", "이야기 듣고 내용 알기"],
            "수학": ["9까지의 수", "덧셈과 뺄셈", "여러 가지 모양", "시계 보기"],
            "통합": ["학교와 가족", "계절과 자연", "우리 주변의 생활"],
        },
        2: {
            "국어": ["문장과 문단", "인물의 마음 짐작하기", "겪은 일 표현하기"],
            "수학": ["세 자리 수", "곱셈구구", "길이와 시간", "자료 정리"],
            "통합": ["동네 탐험", "자연과 우리 생활", "안전한 생활"],
        },
        3: {
            "국어": ["중심 생각 찾기", "문단의 짜임", "의견과 까닭"],
            "수학": ["곱셈과 나눗셈", "분수와 소수", "평면도형", "들이와 무게"],
            "사회": ["우리 고장의 모습", "지도 읽기", "생활 모습의 변화"],
            "과학": ["물질의 성질", "동물의 생활", "자석", "지표의 변화"],
        },
        4: {
            "국어": ["글의 내용 간추리기", "사실과 의견", "문장의 짜임"],
            "수학": ["큰 수", "각도", "곱셈과 나눗셈", "분수의 덧셈과 뺄셈"],
            "사회": ["지역의 위치와 특성", "지역 문제와 주민 참여"],
            "과학": ["식물의 한살이", "물의 상태 변화", "지층과 화석"],
        },
        5: {
            "국어": ["토의와 토론", "근거를 들어 주장하기", "매체 자료 읽기"],
            "수학": ["약수와 배수", "분수의 곱셈", "소수의 곱셈", "도형의 넓이"],
            "사회": ["국토와 우리 생활", "인권과 헌법", "경제 활동"],
            "과학": ["온도와 열", "태양계와 별", "용해와 용액"],
        },
        6: {
            "국어": ["비판적으로 읽기", "발표와 토론", "문학 작품 감상"],
            "수학": ["분수와 소수의 나눗셈", "비와 비율", "원기둥과 원뿔", "비례식"],
            "사회": ["민주주의와 시민 참여", "세계 여러 지역", "지속 가능한 생활"],
            "과학": ["전기의 이용", "연소와 소화", "우리 몸의 구조와 기능"],
        },
    },
    "중학교": {
        1: {
            "국어": ["비유와 상징", "설명 방법", "요약하며 읽기"],
            "수학": ["소인수분해", "정수와 유리수", "문자와 식", "좌표평면"],
            "영어": ["일상생활 표현", "현재·과거 시제", "짧은 글 읽기"],
            "과학": ["지권의 구조", "여러 가지 힘", "생물의 다양성"],
            "사회": ["지도와 지리 정보", "문화와 사회", "정치와 생활"],
        },
        2: {
            "국어": ["주장과 근거", "매체 비판적으로 읽기", "문법과 어휘"],
            "수학": ["유리수와 순환소수", "식의 계산", "일차부등식", "연립방정식", "일차함수"],
            "영어": ["조동사와 비교 표현", "경험 말하기", "문단의 중심 내용"],
            "과학": ["물질의 구성", "전기와 자기", "식물과 동물의 에너지"],
            "사회": ["인권과 헌법", "경제생활", "세계의 지역"],
        },
        3: {
            "국어": ["논증 방법", "문학과 사회", "문법의 체계"],
            "수학": ["실수와 제곱근", "다항식", "이차방정식", "이차함수", "삼각비"],
            "영어": ["관계대명사", "수동태", "주제와 요지 파악"],
            "과학": ["화학 반응의 규칙", "운동과 에너지", "생식과 유전"],
            "사회": ["시장 경제", "국제 사회", "환경과 지속 가능성"],
        },
    },
    "고등학교": {
        1: {
            "공통수학": ["다항식", "방정식과 부등식", "경우의 수", "행렬"],
            "공통국어": ["읽기와 쓰기", "문학 감상", "매체 의사소통"],
            "공통영어": ["문맥 속 어휘", "글의 요지와 주장", "영어 의사소통"],
            "통합과학": ["물질과 규칙성", "시스템과 상호작용", "변화와 다양성"],
            "통합사회": ["인간·사회·환경", "자연환경과 인간", "시장과 지속 가능한 삶"],
        },
        2: {
            "수학": ["함수와 방정식", "수열", "미분의 기초 등 선택 과목 주제"],
            "국어": ["독서와 작문", "문학", "화법과 언어"],
            "영어": ["영어 독해", "영어 작문", "주제별 의사소통"],
            "과학": ["물리·화학·생명·지구과학 선택 과목 주제"],
            "사회": ["정치·경제·사회문화·세계사 등 선택 과목 주제"],
        },
        3: {
            "수학": ["수능형 수학 개념", "함수와 미적분", "확률과 통계·기하"],
            "국어": ["독서 지문 분석", "문학 작품 분석", "화법과 작문"],
            "영어": ["빈칸·순서·삽입 유형", "장문 독해", "어휘와 어법"],
            "과학": ["선택 과목 핵심 개념", "자료 해석", "과학적 추론"],
            "사회": ["선택 과목 핵심 개념", "자료 분석", "사회 현상 탐구"],
        },
    },
}

# 직접 제작한 맛보기 문제. 학년/과목/난이도별 문제를 추가해 확장할 수 있습니다.
QUESTIONS = [
    ("초등학교", 1, "수학", "쉬움", "3 + 2는 얼마일까요?", ["4", "5", "6", "7"], 1, "3에 2를 더하면 5입니다."),
    ("초등학교", 1, "국어", "쉬움", "'사과'는 무엇을 나타내는 낱말일까요?", ["사람", "장소", "물건", "움직임"], 2, "사과는 물건의 이름을 나타내는 낱말입니다."),
    ("초등학교", 2, "수학", "보통", "6 × 4의 값은 얼마일까요?", ["20", "22", "24", "26"], 2, "6을 4번 더하면 24입니다."),
    ("초등학교", 3, "과학", "쉬움", "자석에 잘 붙는 물체는 무엇일까요?", ["나무", "종이", "철 클립", "고무"], 2, "철처럼 철을 포함한 물체는 자석에 붙을 수 있습니다."),
    ("초등학교", 4, "수학", "보통", "직각은 몇 도일까요?", ["45도", "90도", "120도", "180도"], 1, "직각은 90도입니다."),
    ("초등학교", 5, "수학", "보통", "1/2 + 1/4는 얼마일까요?", ["2/6", "2/4", "3/4", "1/8"], 2, "1/2을 2/4로 바꾸면 2/4 + 1/4 = 3/4입니다."),
    ("초등학교", 6, "사회", "어려움", "민주주의에서 국민이 대표자를 뽑는 기본적인 방법은?", ["추첨", "선거", "상속", "임명"], 1, "국민은 선거를 통해 대표자를 뽑습니다."),
    ("중학교", 1, "수학", "쉬움", "(-3) + 7의 값은?", ["-10", "-4", "4", "10"], 2, "수직선에서 -3에서 오른쪽으로 7만큼 이동하면 4입니다."),
    ("중학교", 1, "과학", "보통", "지구의 가장 바깥쪽에 있는 단단한 층은?", ["외핵", "내핵", "맨틀", "지각"], 3, "지각은 지구의 가장 바깥쪽에 있는 층입니다."),
    ("중학교", 2, "수학", "보통", "2x + 3 = 11일 때 x는?", ["3", "4", "5", "7"], 1, "2x = 8이므로 x = 4입니다."),
    ("중학교", 2, "영어", "쉬움", "'went'의 기본형은?", ["go", "gone", "going", "goes"], 0, "went는 go의 과거형입니다."),
    ("중학교", 3, "수학", "어려움", "x² - 5x + 6 = 0의 두 해는?", ["1, 6", "2, 3", "-2, -3", "0, 6"], 1, "(x-2)(x-3)=0이므로 x는 2 또는 3입니다."),
    ("중학교", 3, "과학", "보통", "유전 정보를 전달하는 물질은?", ["물", "DNA", "포도당", "산소"], 1, "DNA에는 생물의 유전 정보가 저장되어 있습니다."),
    ("고등학교", 1, "공통수학", "쉬움", "다항식 3x + 2x를 간단히 하면?", ["5", "5x", "6x", "x"], 1, "동류항끼리 계수를 더하면 5x입니다."),
    ("고등학교", 1, "통합과학", "보통", "원소를 구별하는 기준이 되는 양성자 수는?", ["질량수", "원자번호", "중성자수", "전자껍질 수"], 1, "원자번호는 원자핵 속 양성자 수와 같습니다."),
    ("고등학교", 2, "수학", "보통", "등차수열 2, 5, 8, 11, ...의 공차는?", ["2", "3", "5", "8"], 1, "이웃한 항의 차이는 3입니다."),
    ("고등학교", 2, "영어", "어려움", "다음 중 문법적으로 자연스러운 문장은?", ["She have finished.", "She has finished.", "She having finished.", "She finish has."], 1, "3인칭 단수 주어에는 has를 씁니다."),
    ("고등학교", 3, "수학", "어려움", "함수 f(x)=2x²일 때 f'(x)는?", ["2x", "4x", "x²", "4"], 1, "거듭제곱 미분법에 따라 2x²의 도함수는 4x입니다."),
]


# 학년·과목별 추가 연습 문제 생성기
# 아래 문항은 직접 구성한 연습용 예시이며 공식 교과서 문항이 아닙니다.
_EXTRA_FACTS = {
    "국어": [
        ("문장에서 동작이나 상태를 나타내는 말은 무엇인가요?", ["명사", "동사·형용사", "조사", "감탄사"], 1, "동사와 형용사는 용언으로, 움직임이나 상태를 나타냅니다."),
        ("글을 읽을 때 중심 생각을 찾는 데 가장 도움이 되는 것은?", ["제목과 반복되는 핵심 내용", "글자 색깔", "페이지 수", "글쓴이의 나이"], 0, "제목과 반복되는 내용을 살피면 중심 생각을 파악하기 쉽습니다."),
        ("자신의 주장을 설득력 있게 전달하려면 무엇이 필요할까요?", ["근거", "큰 목소리만", "긴 문장만", "반복되는 인사"], 0, "주장을 뒷받침하는 타당한 근거가 필요합니다."),
        ("인물의 마음을 짐작할 때 살펴볼 것은?", ["말과 행동", "책의 두께", "쪽수", "글씨 크기"], 0, "인물의 말과 행동, 상황을 통해 마음을 짐작할 수 있습니다."),
    ],
    "영어": [
        ("'apple'의 뜻은 무엇인가요?", ["바나나", "사과", "포도", "복숭아"], 1, "apple은 사과라는 뜻입니다."),
        ("빈칸에 알맞은 be동사는? I ___ a student.", ["am", "is", "are", "be"], 0, "주어 I에는 am을 씁니다."),
        ("'yesterday'가 나타내는 시간은?", ["내일", "오늘", "어제", "매일"], 2, "yesterday는 어제를 뜻합니다."),
        ("'library'의 뜻은 무엇인가요?", ["도서관", "병원", "운동장", "시장"], 0, "library는 도서관입니다."),
    ],
    "과학": [
        ("식물이 광합성을 할 때 주로 필요한 것은?", ["빛, 물, 이산화탄소", "모래, 소금, 기름", "플라스틱, 물, 흙", "산소만"], 0, "식물은 빛에너지를 이용해 물과 이산화탄소로 양분을 만듭니다."),
        ("물의 상태가 얼음으로 변하는 현상은?", ["증발", "응결", "응고", "융해"], 2, "액체가 고체로 변하는 것을 응고라고 합니다."),
        ("지구가 태양 주위를 도는 운동은?", ["자전", "공전", "진동", "회전축 이동"], 1, "지구는 태양 주위를 공전합니다."),
        ("소리가 전달되려면 무엇이 필요한가요?", ["매질", "진공만", "빛", "그림자"], 0, "소리는 공기·물·고체 같은 매질을 통해 전달됩니다."),
    ],
    "사회": [
        ("민주 사회에서 공동의 일을 결정할 때 중요한 태도는?", ["서로 의견을 듣고 참여하기", "한 사람만 결정하기", "다른 의견 무시하기", "규칙 없애기"], 0, "민주 사회에서는 다양한 의견을 존중하고 참여합니다."),
        ("지도에서 실제 거리를 줄여 나타낸 비율은?", ["방위", "축척", "기호", "등고선"], 1, "축척은 지도상의 거리와 실제 거리의 비율입니다."),
        ("물건을 사고파는 활동이 이루어지는 곳을 넓게 이르는 말은?", ["시장", "법원", "박물관", "기상대"], 0, "시장은 재화와 서비스의 거래가 이루어지는 곳입니다."),
        ("환경을 보호하는 생활 습관은?", ["일회용품 줄이기", "쓰레기 무단 투기", "물을 계속 틀어두기", "전기 낭비"], 0, "자원과 에너지를 아끼는 행동은 환경 보호에 도움이 됩니다."),
    ],
    "통합": [
        ("학교에서 안전하게 생활하는 방법은?", ["복도에서 뛰지 않기", "계단 난간 타기", "친구 밀기", "위험한 장난하기"], 0, "복도와 계단에서는 걷고 주변을 살펴야 합니다."),
        ("계절이 바뀌면 주변 자연에서 볼 수 있는 변화는?", ["식물과 날씨의 변화", "하루 길이가 항상 같음", "모든 동물이 사라짐", "바다가 없어짐"], 0, "계절에 따라 기온, 낮의 길이, 식물의 모습 등이 달라집니다."),
        ("우리 동네의 문제를 해결하는 좋은 방법은?", ["주민이 의견을 모아 참여하기", "문제를 숨기기", "시설을 함부로 훼손하기", "서로 책임 미루기"], 0, "주민 참여와 협력은 지역 문제 해결에 도움이 됩니다."),
        ("가족과 친구 사이에서 필요한 태도는?", ["존중과 배려", "무시", "놀리기", "약속 어기기"], 0, "서로 존중하고 배려하면 건강한 관계를 만들 수 있습니다."),
    ],
    "수학": [
        ("분수 1/2와 크기가 같은 분수는?", ["2/4", "1/3", "2/3", "3/5"], 0, "분자와 분모에 같은 수를 곱하면 크기가 같습니다."),
        ("직사각형의 넓이를 구하는 방법은?", ["가로 × 세로", "가로 + 세로", "가로 ÷ 세로", "가로 - 세로"], 0, "직사각형의 넓이는 가로와 세로를 곱합니다."),
        ("x + 5 = 12일 때 x의 값은?", ["5", "6", "7", "8"], 2, "양변에서 5를 빼면 x=7입니다."),
        ("삼각형의 내각의 합은?", ["90도", "180도", "270도", "360도"], 1, "삼각형의 세 내각의 합은 180도입니다."),
    ],
}

def add_extra_questions():
    existing = {(q[0], q[1], q[2], q[3], q[4]) for q in QUESTIONS}
    for stage, grades in CURRICULUM.items():
        for grade, subjects in grades.items():
            for subject in subjects:
                bank_subject = subject
                if subject.startswith("공통"):
                    bank_subject = subject.replace("공통", "")
                bank = _EXTRA_FACTS.get(bank_subject, _EXTRA_FACTS.get("통합", []))
                # 모든 학년·과목 조합에 쉬움/보통/어려움 문제를 각각 제공
                for difficulty, offset in (("쉬움", 0), ("보통", 1), ("어려움", 2)):
                    for j in range(2):
                        fact = bank[(offset * 2 + j) % len(bank)]
                        prompt, options, answer, explanation = fact
                        # 문항의 식별성을 위해 학교급·학년별 상황 문구를 붙임
                        label = f"[{stage} {grade}학년 {subject}] "
                        question = (stage, grade, subject, difficulty, label + prompt,
                                    list(options), answer, explanation)
                        key = (stage, grade, subject, difficulty, question[4])
                        if key not in existing:
                            QUESTIONS.append(question)
                            existing.add(key)

add_extra_questions()

REWARDS = {
    "🎩 모자": {"cost": 50, "emoji": "🎩"},
    "🕶️ 선글라스": {"cost": 80, "emoji": "🕶️"},
    "⭐ 별 장식": {"cost": 100, "emoji": "⭐"},
    "🪽 날개": {"cost": 150, "emoji": "🪽"},
    "👑 왕관": {"cost": 250, "emoji": "👑"},
}

def init_state():
    defaults = {
        "points": 0, "xp": 0, "answered": 0, "correct": 0,
        "character": "🐻", "character_name": "공부 곰돌이",
        "owned": [], "equipped": None, "question": None,
        "feedback": None, "last_question_key": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

init_state()


# ---------------- 계정 시스템 ----------------
if "current_user" not in st.session_state:
    st.session_state.current_user = None

if not st.session_state.current_user:
    st.title("🌍 스터디 월드")
    st.subheader("나만의 공부 모험을 시작해요!")
    st.info("닉네임과 비밀번호로 가입하거나 로그인하세요. 실제 개인정보 대신 게임용 닉네임을 사용하세요.")
    login_tab, signup_tab = st.tabs(["🔐 로그인", "✨ 회원가입"])

    with login_tab:
        with st.form("login_form"):
            login_name = st.text_input("닉네임", key="login_name")
            login_pw = st.text_input("비밀번호", type="password", key="login_pw")
            login_submit = st.form_submit_button("로그인", use_container_width=True)
        if login_submit:
            if verify_login(login_name.strip(), login_pw):
                st.session_state.current_user = login_name.strip()
                got_bonus = claim_daily_attendance(login_name.strip())
                streak_bonus = claim_streak_bonus(login_name.strip()) if got_bonus else None
                load_profile(login_name.strip())
                notice = "🎁 오늘의 출석 보상 +20P, +20XP를 받았어요!" if got_bonus else "오늘은 이미 출석 보상을 받았어요. 내일 또 만나요!"
                if streak_bonus:
                    notice += f"\n🔥 {streak_bonus[0]}일 연속 출석 보너스 +{streak_bonus[1]}P, +{streak_bonus[1]}XP!"
                st.session_state.attendance_notice = notice
                st.rerun()
            else:
                st.error("닉네임 또는 비밀번호를 확인해 주세요.")

    with signup_tab:
        with st.form("signup_form"):
            new_name = st.text_input("사용할 닉네임 (2~12자)", key="new_name")
            new_pw = st.text_input("비밀번호 (8자 이상)", type="password", key="new_pw")
            new_pw2 = st.text_input("비밀번호 확인", type="password", key="new_pw2")
            signup_submit = st.form_submit_button("계정 만들기", use_container_width=True)
        if signup_submit:
            clean_name = new_name.strip()
            if not (2 <= len(clean_name) <= 12):
                st.error("닉네임은 2~12자로 입력해 주세요.")
            elif len(new_pw) < 8:
                st.error("비밀번호는 8자 이상으로 설정해 주세요.")
            elif new_pw != new_pw2:
                st.error("비밀번호가 서로 달라요.")
            else:
                ok, msg = create_account(clean_name, new_pw)
                (st.success if ok else st.error)(msg)
    st.caption("데모 버전: 계정 정보는 이 앱의 데이터베이스에 저장됩니다. 다른 사람과 비밀번호를 공유하지 마세요.")
    st.stop()

def level_from_xp(xp):
    return xp // 100 + 1

def get_questions(stage, grade, subject, difficulty):
    # 기존 자체 문항과 사용자가 첨부한 학년별 종합문제집 문항을 함께 제공
    original = [q for q in QUESTIONS if q[0] == stage and q[1] == grade and q[2] == subject and q[3] == difficulty]
    imported = [q for q in STUDY_QUESTIONS if q[0] == stage and q[1] == grade and q[2] == subject and q[3] == difficulty]
    return original + imported

st.title("🎮 스터디 월드")
st.caption("공부하고, 포인트를 모으고, 나만의 캐릭터를 꾸며 보세요!")
if st.session_state.get("achievement_notice"):
    st.success("🏅 새 업적 달성: " + ", ".join(st.session_state.achievement_notice))
    st.session_state.achievement_notice = []
if st.session_state.get("attendance_notice"):
    st.success(st.session_state.attendance_notice)
    st.session_state.attendance_notice = None
st.caption(f"📅 누적 출석일: {attendance_count(st.session_state.current_user)}일 · 🔥 현재 연속 출석: {get_attendance_streak(st.session_state.current_user)}일 · 매일 첫 로그인 시 20P와 20XP 지급")
head_user, head_logout = st.columns([5, 1])
head_user.write(f"👤 로그인: **{st.session_state.current_user}**")
if head_logout.button("로그아웃"):
    save_profile()
    st.session_state.current_user = None
    st.rerun()

# 상단 상태창
level = level_from_xp(st.session_state.xp)
a, b, c, d = st.columns(4)
a.metric("🪙 보유 포인트", f"{st.session_state.points} P")
b.metric("⭐ 레벨", f"Lv. {level}")
c.metric("📝 푼 문제", f"{st.session_state.answered}개")
d.metric("🎯 정답", f"{st.session_state.correct}개")
st.progress((st.session_state.xp % 100) / 100, text=f"다음 레벨까지 {100 - st.session_state.xp % 100} XP")

tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs(["📖 문제 풀기", "🎨 캐릭터 꾸미기", "🗺️ 학습 과정", "🏆 랭킹·프로필", "🤝 친구", "📚 제공 문제은행"])

with tab1:
    st.subheader("오늘의 공부")
    left, right = st.columns([1, 2])
    with left:
        stage = st.selectbox("학교급", ["초등학교", "중학교", "고등학교"])
        grade = st.selectbox("학년", list(range(1, 7)) if stage == "초등학교" else [1, 2, 3],
                             format_func=lambda x: f"{x}학년")
        subjects = list(dict.fromkeys(
            list(CURRICULUM[stage][grade].keys()) +
            [q[2] for q in STUDY_QUESTIONS if q[0] == stage and q[1] == grade]
        ))
        subject = st.selectbox("과목", subjects)
        difficulty = st.radio("난이도", ["쉬움", "보통", "어려움"], horizontal=True)
        reward_by_difficulty = {"쉬움": 10, "보통": 20, "어려움": 30}
        st.info(f"정답 보상: **{reward_by_difficulty[difficulty]}P + {reward_by_difficulty[difficulty]}XP**")
        st.caption("첨부된 초1~고3 전과목 문제집 문항이 학년·과목·난이도에 맞춰 출제됩니다.")
    with right:
        pool = get_questions(stage, grade, subject, difficulty)
        qkey = (stage, grade, subject, difficulty)
        if not pool:
            st.warning("이 조합의 예시 문제는 아직 준비 중이에요. 다른 과목이나 난이도를 선택해 주세요.")
            st.caption("문제는 QUESTIONS 목록에 같은 형식으로 추가하면 됩니다.")
        else:
            if st.session_state.last_question_key != qkey or st.session_state.question is None:
                previous = st.session_state.get("question")
                candidates = [item for item in pool if item[4] != (previous[4] if previous else None)]
                st.session_state.question = random.choice(candidates or pool)
                st.session_state.feedback = None
                st.session_state.last_question_key = qkey
                st.session_state["question_history_" + "_".join(map(str, qkey))] = []
            q = st.session_state.question
            st.markdown(f"### ❓ {q[4]}")
            choice = st.radio("정답을 선택하세요.", q[5], key=f"answer_{st.session_state.answered}_{q[4]}")
            if st.button("정답 확인하기", type="primary", use_container_width=True):
                if st.session_state.feedback is None:
                    st.session_state.answered += 1
                    if q[5].index(choice) == q[6]:
                        reward = reward_by_difficulty[difficulty]
                        st.session_state.points += reward
                        st.session_state.xp += reward
                        st.session_state.correct += 1
                        st.session_state.feedback = ("correct", f"정답이에요! +{reward}P, +{reward}XP")
                        save_profile()
                    else:
                        st.session_state.feedback = ("wrong", f"아쉬워요! 정답은 '{q[5][q[6]]}'입니다.")
                    save_profile()
                    unlocked_now = update_achievements(st.session_state.current_user)
                    if unlocked_now:
                        st.session_state.achievement_notice = unlocked_now
            if st.session_state.feedback:
                status, message = st.session_state.feedback
                if status == "correct":
                    st.success(message)
                else:
                    st.error(message)
                st.info("💡 " + q[7])
                if st.button("다음 문제 ➜", use_container_width=True):
                    current_text = st.session_state.question[4]
                    history_key = "question_history_" + "_".join(map(str, qkey))
                    history = st.session_state.get(history_key, [])
                    history.append(current_text)
                    unseen = [item for item in pool if item[4] not in history]
                    if not unseen:
                        history = [current_text]
                        unseen = [item for item in pool if item[4] != current_text]
                    st.session_state[history_key] = history
                    if unseen:
                        st.session_state.question = random.choice(unseen)
                        st.session_state.feedback = None
                        st.rerun()
                    else:
                        st.warning("이 조합의 모든 문제를 풀었어요. 다른 난이도나 과목을 선택해 주세요.")

with tab6:
    st.subheader("📚 제공 문제은행")
    st.caption(f"제공된 문제은행 {len(QUESTION_BANK)}문항 · 학년/과목별로 찾아보고 정답과 해설을 확인할 수 있어요.")
    stage_names = list(dict.fromkeys(q[0] for q in QUESTION_BANK))
    selected_stage = st.selectbox("학교급", stage_names, key="bank_stage")
    stage_rows = [q for q in QUESTION_BANK if q[0] == selected_stage]
    grade_names = list(dict.fromkeys(q[1] for q in stage_rows))
    selected_grade = st.selectbox("학년", grade_names, format_func=lambda x: "수능" if x == 0 else f"{x}학년", key="bank_grade")
    subject_names = list(dict.fromkeys(q[2] for q in stage_rows if q[1] == selected_grade))
    selected_subject = st.selectbox("과목", subject_names, key="bank_subject")
    chosen = [q for q in stage_rows if q[1] == selected_grade and q[2] == selected_subject]
    show_answers = st.toggle("정답과 해설 보기", value=False, key="bank_answers")
    for number, item in enumerate(chosen, 1):
        st.markdown(f"**문제 {number}. {item[3]}**")
        if show_answers:
            st.success(f"정답: {item[4]}")
            st.caption("해설: " + item[5])
        st.divider()


with tab2:
    st.subheader("나만의 캐릭터")
    col1, col2 = st.columns([1, 2])
    with col1:
        st.markdown(f"<div style='font-size:100px;text-align:center'>{st.session_state.character}</div>", unsafe_allow_html=True)
        if st.session_state.equipped:
            st.markdown(f"<div style='font-size:36px;text-align:center'>{st.session_state.equipped}</div>", unsafe_allow_html=True)
        st.markdown(f"<h3 style='text-align:center'>{st.session_state.character_name}</h3>", unsafe_allow_html=True)
    with col2:
        st.write("캐릭터 종류")
        char = st.selectbox("캐릭터 선택", ["🐻", "🐱", "🐰", "🦊", "🐸", "🐼", "🐧", "🐲"],
                            index=["🐻", "🐱", "🐰", "🦊", "🐸", "🐼", "🐧", "🐲"].index(st.session_state.character))
        name = st.text_input("캐릭터 이름", value=st.session_state.character_name, max_chars=12)
        if st.button("캐릭터 적용"):
            st.session_state.character = char
            st.session_state.character_name = name.strip() or "내 캐릭터"
            save_profile()
            st.success("캐릭터를 변경했어요!")
        st.divider()
        st.write("🛍️ 아이템 상점")
        for item, info in REWARDS.items():
            c1, c2, c3 = st.columns([2, 1, 1])
            c1.write(f"{item} — {info['cost']}P")
            if item in st.session_state.owned:
                c2.write("보유 중")
                if c3.button("착용", key=f"equip_{item}"):
                    st.session_state.equipped = info["emoji"]
                    save_profile()
                    st.rerun()
            elif c2.button("구매", key=f"buy_{item}", disabled=st.session_state.points < info["cost"]):
                st.session_state.points -= info["cost"]
                st.session_state.owned.append(item)
                st.session_state.equipped = info["emoji"]
                save_profile()
                st.success(f"{item} 구매 완료!")
                st.rerun()
        if st.session_state.equipped and st.button("장식 벗기"):
            st.session_state.equipped = None
            save_profile()
            st.rerun()

with tab3:
    st.subheader("학년별 학습 과정")
    st.caption("아래는 학년별 대표 학습 주제를 정리한 예시입니다. 실제 학교 교육과정과 교과서에 따라 단원명과 순서는 달라질 수 있어요.")
    stage_view = st.selectbox("과정 선택", list(CURRICULUM.keys()), key="curriculum_stage")
    grade_view = st.selectbox("학년 선택", list(CURRICULUM[stage_view].keys()),
                              format_func=lambda x: f"{x}학년", key="curriculum_grade")
    for subj, topics in CURRICULUM[stage_view][grade_view].items():
        with st.expander(f"📘 {subj}", expanded=True):
            for topic in topics:
                st.write("• " + topic)


with tab4:
    st.subheader("🏆 전체 랭킹 TOP 20")
    st.caption("랭킹은 누적 경험치(XP)를 기준으로 정렬됩니다.")
    leaderboard = get_leaderboard()
    if leaderboard:
        for rank, row in enumerate(leaderboard, start=1):
            username, points, xp, correct = row
            marker = "👑" if rank == 1 else ("🥈" if rank == 2 else ("🥉" if rank == 3 else f"{rank}."))
            is_me = username == st.session_state.current_user
            st.write(f"{marker} **{username}**" + ("  ← 나" if is_me else "") +
                     f"  · Lv.{level_from_xp(xp)} · {xp} XP · 정답 {correct}개")
    else:
        st.write("아직 랭킹 데이터가 없어요. 첫 번째 도전자가 되어 보세요!")

    st.divider()
    st.subheader("👤 내 프로필")
    p1, p2, p3 = st.columns(3)
    p1.metric("현재 레벨", f"Lv. {level_from_xp(st.session_state.xp)}")
    p2.metric("누적 경험치", f"{st.session_state.xp} XP")
    p3.metric("정답률", f"{(st.session_state.correct / st.session_state.answered * 100):.1f}%" if st.session_state.answered else "0%")
    st.write(f"캐릭터: {st.session_state.character} **{st.session_state.character_name}**")
    st.write(f"보유 아이템: {', '.join(st.session_state.owned) if st.session_state.owned else '아직 없어요'}")
    st.divider()
    st.subheader("🏅 업적 도감")
    update_achievements(st.session_state.current_user)
    unlocked_ids = get_unlocked_achievements(st.session_state.current_user)
    for aid, info in ACHIEVEMENTS.items():
        if aid in unlocked_ids:
            st.success(f"{info['emoji']} **{info['title']}** — {info['description']}")
        else:
            st.write(f"🔒 **{info['title']}** — {info['description']}")


with tab5:
    st.subheader("🤝 친구")
    st.write("친구의 **스터디 월드 닉네임**으로 친구 신청을 보낼 수 있어요.")

    with st.form("friend_request_form"):
        friend_name = st.text_input("친구 닉네임", max_chars=12)
        request_submit = st.form_submit_button("친구 신청 보내기")
    if request_submit:
        ok, message = send_friend_request(st.session_state.current_user, friend_name)
        if ok:
            st.success(message)
        else:
            st.warning(message)

    st.divider()
    st.subheader("📨 받은 친구 신청")
    incoming = get_friend_requests(st.session_state.current_user)
    if incoming:
        for requester in incoming:
            r1, r2, r3 = st.columns([3, 1, 1])
            r1.write(f"**{requester}**")
            if r2.button("수락", key=f"accept_{requester}"):
                respond_friend_request(st.session_state.current_user, requester, True)
                st.success(f"{requester}님과 친구가 되었어요!")
                st.rerun()
            if r3.button("거절", key=f"reject_{requester}"):
                respond_friend_request(st.session_state.current_user, requester, False)
                st.rerun()
    else:
        st.caption("새로운 친구 신청이 없어요.")

    st.divider()
    st.subheader("⭐ 내 친구 목록")
    friends = get_friends(st.session_state.current_user)
    if friends:
        for friend in friends:
            f1, f2 = st.columns([4, 1])
            f1.write(f"👤 {friend}")
            if f2.button("삭제", key=f"remove_{friend}"):
                remove_friend(st.session_state.current_user, friend)
                st.rerun()

        st.subheader("🏅 친구 랭킹")
        for rank, row in enumerate(get_friend_leaderboard(st.session_state.current_user), start=1):
            username, xp, correct, points = row
            me_tag = " ← 나" if username == st.session_state.current_user else ""
            st.write(f"{rank}위 · **{username}**{me_tag} · Lv.{level_from_xp(xp)} · {xp} XP · 정답 {correct}개")
    else:
        st.info("아직 친구가 없어요. 닉네임으로 친구 신청을 보내 보세요!")

    st.divider()
    st.subheader("💬 친구 채팅")
    st.caption("친구로 등록된 사용자와만 대화할 수 있어요. 주소, 전화번호, 비밀번호 등 개인정보는 채팅에 쓰지 마세요.")
    if friends:
        chat_friend = st.selectbox("대화할 친구", friends, key="chat_friend_select")
        messages = get_chat_messages(st.session_state.current_user, chat_friend)
        with st.container(height=300, border=True):
            if messages:
                for sender, receiver, message, sent_at in messages:
                    who = "나" if sender == st.session_state.current_user else sender
                    with st.chat_message("user" if sender == st.session_state.current_user else "assistant"):
                        st.caption(f"{who} · {sent_at}")
                        st.write(message)
                    st.divider()
            else:
                st.caption("아직 대화가 없어요. 첫 메시지를 보내 보세요!")
        with st.form("chat_send_form", clear_on_submit=True):
            chat_text = st.text_input("메시지 (최대 500자)", max_chars=500)
            chat_submit = st.form_submit_button("보내기")
        if chat_submit:
            ok, msg = send_chat_message(st.session_state.current_user, chat_friend, chat_text)
            if ok:
                st.success(msg)
                st.rerun()
            else:
                st.warning(msg)
    else:
        st.info("채팅을 사용하려면 먼저 친구를 추가해 주세요.")

st.divider()
st.caption("스터디 월드 4차 데모 · 업적, 연속 출석 보상, 친구 채팅도 SQLite에 저장됩니다. 실제 공개 서비스에서는 외부 데이터베이스와 보안 설정을 추가하는 것을 권장합니다.")
