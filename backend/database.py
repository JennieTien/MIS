from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import NullPool

from .config import DATABASE_URL, DATA_DIR, DB_NULLPOOL, ON_VERCEL


class Base(DeclarativeBase):
    pass


def make_engine(url: str = DATABASE_URL):
    # 上傳檔案的資料夾由 storage.LocalStorage 在需要時建立；這裡只為 SQLite 建立資料夾，
    # 使用 PostgreSQL + Supabase Storage（Vercel）時完全不寫入磁碟。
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
        if DB_NULLPOOL:
            return create_engine(url, poolclass=NullPool, connect_args=connect_args)
        if ON_VERCEL:
            # Vercel 會重複使用同一個函式實例處理多個請求：每個實例保留少量連線重複使用。
            # 每次都重新連線（TCP + TLS + 連線池驗證）實測每個請求多約 0.5 秒。
            # 連線數很少（每個實例最多 2 條、忙碌時暫時 5 條），Supabase 的連線池可輕鬆承受；
            # 實例閒置被凍結後連線可能已被切斷，pool_pre_ping 會先檢查並自動重連，pool_recycle 定期換新。
            return create_engine(url, pool_size=2, max_overflow=3, pool_timeout=10, pool_recycle=300,
                                 pool_pre_ping=True, connect_args=connect_args)
        return create_engine(url, pool_pre_ping=True, connect_args=connect_args)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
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
