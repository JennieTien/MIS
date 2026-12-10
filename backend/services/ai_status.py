"""AI 服務狀態：讓 Admin 確認目前使用哪個供應商、金鑰是否設定、是否真的連得上。

- status()：只讀設定與資料庫紀錄，不呼叫外部服務，也不回傳任何金鑰內容。
- verify()：DX_AI_PROVIDER=claude 時呼叫 Models API 查詢模型資訊，驗證金鑰與模型存取權限；
  這個請求不產生文字，不會計費。Demo 模式不會連線。
"""
from __future__ import annotations

import importlib.util
import os

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import AI_PROVIDER
from ..models import AIAnalysis

MODEL = "claude-opus-5-5"


def _credential_hint() -> str:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "ANTHROPIC_API_KEY"
    if os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return "ANTHROPIC_AUTH_TOKEN"
    return ""


def status(db: Session) -> dict:
    last_real = db.scalar(select(func.max(AIAnalysis.created_at)).where(
        AIAnalysis.is_demo.is_(False), AIAnalysis.kind.in_(["vision", "copy", "marketing_copy"])))
    cred = _credential_hint()
    provider = "claude" if AI_PROVIDER == "claude" else "demo"
    if provider == "demo":
        summary = "Demo 模式：未連接 AI。照片只做品質檢查，描述以範本組合，皆標示 Demo。"
    elif cred:
        summary = f"已設定 Claude（{MODEL}），憑證來源 {cred}；請按「測試連線」確認實際可用。"
    else:
        summary = ("已設定 Claude，但伺服器環境變數中找不到 ANTHROPIC_API_KEY。"
                   "若未以其他方式登入，AI 功能會失敗並提示賣家改為手動填寫。")
    return {
        "provider": provider,
        "model": MODEL if provider == "claude" else None,
        "sdk_installed": importlib.util.find_spec("anthropic") is not None,
        "credential_source": cred or None,
        "last_real_ai_result": last_real.isoformat() if last_real else None,
        "summary": summary,
        "features": {
            "recognition": "claude" if provider == "claude" else "demo",
            "condition": "claude" if provider == "claude" else "demo",
            "description": "claude" if provider == "claude" else "demo-template",
            "marketing": "claude" if provider == "claude" else "demo-template",
            "pricing": "rule-based",
            "ar": "device-webxr",
        },
    }


def verify() -> dict:
    if AI_PROVIDER != "claude":
        return {"ok": False, "provider": "demo", "message": "目前為 Demo 模式，沒有設定 AI 服務，因此不測試連線。"}
    try:
        import anthropic
    except ImportError:
        return {"ok": False, "provider": "claude", "message": "伺服器未安裝 anthropic 套件（pip install anthropic）。"}
    try:
        m = anthropic.Anthropic(max_retries=0, timeout=15.0).models.retrieve(MODEL)
    except anthropic.AuthenticationError:
        return {"ok": False, "provider": "claude", "message": "金鑰無效或未設定（401）。"}
    except anthropic.PermissionDeniedError:
        return {"ok": False, "provider": "claude", "message": "金鑰沒有此模型的使用權限（403）。"}
    except anthropic.NotFoundError:
        return {"ok": False, "provider": "claude", "message": f"找不到模型 {MODEL}（404）。"}
    except anthropic.APIConnectionError:
        return {"ok": False, "provider": "claude", "message": "無法連線到 Anthropic API，請檢查網路或防火牆。"}
    except anthropic.APIStatusError as e:
        return {"ok": False, "provider": "claude", "message": f"API 回應錯誤（{e.status_code}）。"}
    except Exception as e:  # 例如完全沒有憑證時 SDK 會在送出前就拋出錯誤
        return {"ok": False, "provider": "claude", "message": f"無法建立連線：{type(e).__name__}"}
    return {"ok": True, "provider": "claude", "message": f"連線成功，可使用模型 {m.display_name}（{m.id}）。"}
