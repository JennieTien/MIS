from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import NullPool

from .config import DATABASE_URL, DATA_DIR, MEASURE_DIR, SERVERLESS_DB, UPLOAD_DIR


class Base(DeclarativeBase):
    pass


def make_engine(url: str = DATABASE_URL):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    MEASURE_DIR.mkdir(parents=True, exist_ok=True)

    if url.startswith("postgres://"):  # Render / Heroku 風格的網址
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]

    if not url.startswith("sqlite"):
        # PostgreSQL：預訂時以 SELECT ... FOR UPDATE 鎖定買家與商品列（見 services/reservations.py），
        # 再搭配條件式 UPDATE 與部分唯一索引，避免重複預訂。
        # prepare_threshold=None：不使用 prepared statements。Supabase 的交易模式連線池（port 6543）
        # 每個交易可能換一條實際連線，prepared statements 會出現「已存在／不存在」的錯誤。
        connect_args = {"prepare_threshold": None, "connect_timeout": 10}
        if SERVERLESS_DB:
            # Serverless（Vercel）：每次請求用完就關閉連線，由 Supabase 的連線池負責共用，
            # 避免大量函式實例各自保留閒置連線而用光資料庫的連線數。
            return create_engine(url, poolclass=NullPool, connect_args=connect_args)
        return create_engine(url, pool_pre_ping=True, connect_args=connect_args)

    eng = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

    @event.listens_for(eng, "connect")
    def _on_connect(dbapi_conn, _rec):
        # 交由 SQLAlchemy 控制交易，並在每次交易開始時取得寫入鎖（BEGIN IMMEDIATE），
        # 讓「鎖定商品 + 檢查每人預訂上限」等操作在資料庫層級序列化，避免重複預訂。
        dbapi_conn.isolation_level = None
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA journal_mode=WAL")
        cur.close()

    @event.listens_for(eng, "begin")
    def _on_begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    return eng


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
