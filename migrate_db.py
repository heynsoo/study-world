"""Copy existing Study World SQLite records into the Supabase PostgreSQL database."""
from pathlib import Path
import sqlite3
import tomllib
import psycopg

BASE = Path(__file__).resolve().parent
SQLITE_FILE = BASE / "study_world_backup.db.db"
SECRETS_FILE = BASE / ".streamlit" / "secrets.toml"
TABLES = [
    "users",
    "attendance",
    "friend_requests",
    "friendships",
    "achievements",
    "streak_rewards",
    "chat_messages",
]


def main():
    if not SQLITE_FILE.exists():
        raise SystemExit(
            f"원본 데이터 파일을 찾을 수 없습니다: {SQLITE_FILE.name}\n"
            "이 파일과 migrate_db.py를 같은 폴더에 두세요."
        )
    if not SECRETS_FILE.exists():
        raise SystemExit(".streamlit/secrets.toml 파일을 찾을 수 없습니다.")

    with SECRETS_FILE.open("rb") as f:
        database_url = tomllib.load(f).get("DATABASE_URL")
    if not database_url:
        raise SystemExit("secrets.toml에서 DATABASE_URL을 찾을 수 없습니다.")

    source = sqlite3.connect(SQLITE_FILE)
    source.row_factory = sqlite3.Row
    try:
        with psycopg.connect(database_url) as target:
            with target.cursor() as cur:
                for table in TABLES:
                    columns = [row[1] for row in source.execute(f'PRAGMA table_info("{table}")')]
                    if not columns:
                        print(f"건너뜀: {table} (원본에 테이블이 없음)")
                        continue
                    rows = source.execute(f'SELECT * FROM "{table}"').fetchall()
                    if not rows:
                        print(f"{table}: 0개 (옮길 데이터 없음)")
                        continue
                    col_sql = ", ".join('"' + c.replace('"', '""') + '"' for c in columns)
                    placeholders = ", ".join(["%s"] * len(columns))
                    query = f'INSERT INTO "{table}" ({col_sql}) VALUES ({placeholders}) ON CONFLICT DO NOTHING'
                    cur.executemany(query, [tuple(row) for row in rows])
                    print(f"{table}: {len(rows)}개 읽음, {cur.rowcount}개 추가")

                # Keep future chat message IDs above the IDs copied from SQLite.
                cur.execute("SELECT pg_get_serial_sequence('chat_messages', 'id')")
                sequence = cur.fetchone()[0]
                if sequence:
                    cur.execute("SELECT COALESCE(MAX(id), 0) FROM chat_messages")
                    max_id = cur.fetchone()[0]
                    if max_id > 0:
                        cur.execute("SELECT setval(%s, %s, true)", (sequence, max_id))
            target.commit()
    finally:
        source.close()
    print("\n데이터 이전 작업이 끝났습니다. 원본 SQLite 파일은 그대로 보존했습니다.")


if __name__ == "__main__":
    main()
