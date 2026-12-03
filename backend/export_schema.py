"""從 SQLAlchemy 模型產生 PostgreSQL 的 CREATE TABLE / INDEX 語法。

    python -m backend.export_schema > docs/schema_postgres.sql

資料表結構以 backend/models.py 為唯一來源；這份 SQL 只是方便閱讀與審查，修改模型後請重新產生。
應用程式本身啟動時會自動建立資料表，不需要手動執行這份 SQL。
"""
import sys

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from . import models  # noqa: F401  （載入模型，註冊所有資料表）
from .database import Base

HEADER = """-- NCCU Dorm Market：PostgreSQL schema（由 backend/export_schema.py 自動產生，請勿手動修改）
-- 來源：backend/models.py。主鍵、外鍵、索引、CHECK 限制與部分唯一索引都由模型定義。
"""


def main() -> None:
    dialect = postgresql.dialect()
    out = [HEADER]
    for table in Base.metadata.sorted_tables:
        out.append(str(CreateTable(table).compile(dialect=dialect)).strip() + ";\n")
        for index in sorted(table.indexes, key=lambda i: i.name):
            out.append(str(CreateIndex(index).compile(dialect=dialect)).strip() + ";\n")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write("\n".join(out))


if __name__ == "__main__":
    main()
