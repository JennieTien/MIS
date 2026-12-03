"""AI 智慧品管：可替換的視覺分析服務介面。

原則：
- AI 只能就「外觀」提出建議（類型、瑕疵、新舊程度），賣家可修改，最終由 Staff 人工確認。
- AI 絕不能僅憑照片判定電器功能正常；功能狀態只由實際測試決定。
- Demo 實作不是 AI：只做可實際計算的照片品質檢查（解析度、亮度、清晰度），
  並以 is_demo=True 回傳，前端必須顯示「Demo／非 AI 判讀」。
"""
from __future__ import annotations

import base64
import io
import logging
from pathlib import Path
from typing import List, Literal, Optional, Protocol

from PIL import Image, ImageFilter, ImageStat
from pydantic import BaseModel, Field

from ..config import AI_PROVIDER

log = logging.getLogger("dorm_exchange.ai")

CATEGORY_SLUGS = ["mini_fridge", "dehumidifier", "fan", "storage", "other"]


class PhotoCheck(BaseModel):
    file: str
    width: int
    height: int
    issues: List[str]


class VisionResult(BaseModel):
    provider: str
    is_demo: bool
    category_guess: Optional[str] = None       # 類別 slug，無法判斷時為 None
    detected_type: Optional[str] = None        # 例如「電風扇（立扇）」
    defects: List[str] = Field(default_factory=list)
    condition_suggestion: Optional[int] = None  # 1-5，僅供參考
    condition_notes: str = ""
    recommend_donation: bool = False
    photo_checks: List[PhotoCheck] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)
    function_claim: Literal["not_assessed"] = "not_assessed"  # 永遠不從照片判定功能


class VisionProvider(Protocol):
    name: str

    def analyze(self, images: list[Path], context: dict) -> VisionResult: ...


def photo_quality(path: Path) -> PhotoCheck:
    """真實計算的照片品質檢查（非 AI）。"""
    with Image.open(path) as im:
        w, h = im.size
        gray = im.convert("L")
        gray.thumbnail((800, 800))
        brightness = ImageStat.Stat(gray).mean[0]
        edges = gray.filter(ImageFilter.FIND_EDGES)
        sharpness = ImageStat.Stat(edges).var[0]
    issues = []
    if min(w, h) < 480:
        issues.append("解析度偏低，建議重新拍攝")
    if brightness < 60:
        issues.append("照片偏暗，建議在光線充足處拍攝")
    elif brightness > 215:
        issues.append("照片過曝，細節可能看不清楚")
    if sharpness < 60:
        issues.append("照片可能模糊，請對焦後重拍")
    return PhotoCheck(file=path.name, width=w, height=h, issues=issues)


class DemoVisionProvider:
    """Demo：不呼叫任何 AI 模型。只做照片品質檢查，不產生任何瑕疵或新舊程度判斷。"""
    name = "demo-photo-check"

    def analyze(self, images: list[Path], context: dict) -> VisionResult:
        checks = [photo_quality(p) for p in images]
        return VisionResult(
            provider=self.name, is_demo=True, photo_checks=checks,
            notes=["Demo 模式：尚未連接 AI 視覺服務，未進行瑕疵或新舊程度辨識。",
                   "以上僅為照片品質檢查（解析度、亮度、清晰度），請自行評估外觀並如實填寫。"],
        )


class _ClaudeVisionOutput(BaseModel):
    category_guess: Optional[Literal["mini_fridge", "dehumidifier", "fan", "storage", "storage_box", "hanger",
                                    "kitchenware", "bedding", "other"]]
    detected_type: Optional[str]
    defects: List[str]
    condition_suggestion: Optional[int]
    condition_notes: str
    recommend_donation: bool


CLAUDE_SYSTEM = """你是政大宿舍二手物平台的外觀品管助理。你會看到賣家上傳的商品照片。
請只根據照片中「看得到」的內容回答，使用繁體中文：
- category_guess：從 mini_fridge(小冰箱)、dehumidifier(除濕機)、fan(電風扇)、storage(整理櫃)、storage_box(收納箱)、
  hanger(衣架)、kitchenware(廚具)、bedding(寢具)、other 中選一個；看不出來就填 null。
- detected_type：簡短描述商品類型。
- defects：列出照片中清楚可見的刮痕、髒污、破損、變色、缺件等；看不到就回傳空陣列，不要猜測。
- condition_suggestion：外觀新舊程度 1-5（5 = 近全新）；照片不足以判斷時填 null。
- condition_notes：一兩句說明判斷依據。
- recommend_donation：外觀嚴重破損、髒污到不適合出售時才填 true。
嚴格禁止：判斷或暗示電器能否正常運作。電器功能只能由實際通電測試確認，與照片無關。"""


class ClaudeVisionProvider:
    name = "claude-opus-5-5"

    def analyze(self, images: list[Path], context: dict) -> VisionResult:
        import anthropic  # 只有啟用時才需要安裝

        checks = [photo_quality(p) for p in images]
        content = []
        for p in images[:4]:
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": _jpeg_b64(p)}})
        content.append({"type": "text", "text": f"賣家填寫的商品名稱：{context.get('title') or '（未填）'}。請分析外觀。"})

        client = anthropic.Anthropic()
        resp = client.beta.messages.parse(
            model="claude-opus-5-5",
            max_tokens=16000,
            system=CLAUDE_SYSTEM,
            messages=[{"role": "user", "content": content}],
            output_format=_ClaudeVisionOutput,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            raise RuntimeError("AI 服務未回傳分析結果")
        out = resp.parsed_output
        cond = out.condition_suggestion
        if cond is not None and not 1 <= cond <= 5:
            cond = None
        return VisionResult(
            provider=self.name, is_demo=False, category_guess=out.category_guess, detected_type=out.detected_type,
            defects=out.defects, condition_suggestion=cond, condition_notes=out.condition_notes,
            recommend_donation=out.recommend_donation, photo_checks=checks,
            notes=["AI 建議僅供參考，請確認後再送出；最終品管由工作人員人工確認。",
                   "AI 不會從照片判定電器功能，功能狀態以入庫實際測試為準。"],
        )


def _jpeg_b64(path: Path) -> str:
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((1568, 1568))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
    return base64.standard_b64encode(buf.getvalue()).decode()


def get_vision_provider() -> VisionProvider:
    if AI_PROVIDER == "claude":
        return ClaudeVisionProvider()
    return DemoVisionProvider()
