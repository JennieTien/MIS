"""Vercel 進入點：Vercel 會在專案根目錄的 app.py 找名為 app 的 FastAPI 物件。

本機、Docker 與 Render 仍然執行 backend.main:app，這個檔案只是轉接。
"""
from backend.main import app  # noqa: F401
