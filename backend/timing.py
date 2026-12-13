"""每個請求的資料庫用量量測，放在回應的 Server-Timing 標頭（瀏覽器開發人員工具 Network → Timing 可看到）。

  db;desc="N queries";dur=…    這次請求執行的 SQL 次數與花費的時間（毫秒）
  connect;desc="N new";dur=…   這次請求新建立的資料庫連線數與花費的時間
  total;dur=…                  整個請求在伺服器上的處理時間

只有數字，不含任何資料內容。用來找出查詢次數太多（N+1）或資料庫往返太慢的 API。
"""
import time
from contextvars import ContextVar

from sqlalchemy import event
from sqlalchemy.engine import Engine

_stats: ContextVar[dict | None] = ContextVar("db_timing", default=None)


def start() -> dict:
    s = {"queries": 0, "db": 0.0, "connects": 0, "connect": 0.0, "t0": time.perf_counter()}
    _stats.set(s)  # 同一個 dict 會被複製到處理請求的執行緒，計數可以累加回來
    return s


def header(s: dict) -> str:
    total = (time.perf_counter() - s["t0"]) * 1000
    return (f'db;desc="{s["queries"]} queries";dur={s["db"] * 1000:.1f}, '
            f'connect;desc="{s["connects"]} new";dur={s["connect"] * 1000:.1f}, total;dur={total:.1f}')


def install(engine: Engine) -> None:
    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):
        conn.info["dx_q0"] = time.perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):
        s = _stats.get()
        t0 = conn.info.pop("dx_q0", None)
        if s is not None and t0 is not None:
            s["queries"] += 1
            s["db"] += time.perf_counter() - t0

    @event.listens_for(engine, "do_connect")
    def _connect_start(dialect, conn_rec, cargs, cparams):
        conn_rec.info["dx_c0"] = time.perf_counter()

    @event.listens_for(engine, "connect")
    def _connected(dbapi_conn, conn_rec):
        s = _stats.get()
        t0 = conn_rec.info.pop("dx_c0", None)
        if s is not None and t0 is not None:
            s["connects"] += 1
            s["connect"] += time.perf_counter() - t0
