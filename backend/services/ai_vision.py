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
from typing import List, Literal, Optional, Protocol, Union

from PIL import Image, ImageFilter, ImageStat
from pydantic import BaseModel, Field

from ..config import AI_PROVIDER

log = logging.getLogger("nccu_dorm_market.ai")

CATEGORY_SLUGS = ["mini_fridge", "dehumidifier", "fan", "storage", "storage_box", "hanger", "kitchenware", "bedding",
                  "other"]

# 外觀評級（AI 建議）。對應賣家自評星數只是「套用」時的預設值，賣家可再修改；
# Staff 品管仍使用 A/B/C，Poor 不上架、建議捐贈或回收。
CONDITION_GRADES = {"like_new": ("Like New", "近全新", 5), "good": ("Good", "良好", 4),
                    "fair": ("Fair", "普通，使用痕跡明顯", 3), "poor": ("Poor", "磨損嚴重", 2)}


class PhotoCheck(BaseModel):
    file: str
    width: int
    height: int
    issues: List[str]


class VisionResult(BaseModel):
    provider: str
    is_demo: bool
    # 3-1 商品辨識
    category_guess: Optional[str] = None       # 類別 slug，無法判斷時為 None
    detected_type: Optional[str] = None        # 例如「電風扇（立扇）」
    product_name: Optional[str] = None         # 建議商品名稱
    brand: Optional[str] = None                # 只有照片上看得到品牌字樣／標誌時才填
    model_number: Optional[str] = None         # 只有照片上看得到型號時才填
    recognition_confidence: Optional[Literal["high", "medium", "low"]] = None
    # 3-2 外觀評級
    condition_grade: Optional[Literal["like_new", "good", "fair", "poor"]] = None
    condition_suggestion: Optional[int] = None  # 1-5（由 condition_grade 對應），僅供參考
    condition_notes: str = ""
    defects: List[str] = Field(default_factory=list)
    recommend_donation: bool = False
    # 照片品質（真實計算）與補拍建議
    photo_checks: List[PhotoCheck] = Field(default_factory=list)
    retake_suggestions: List[str] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)
    function_claim: Literal["not_assessed"] = "not_assessed"  # 永遠不從照片判定功能


class NamedImage(bytes):
    """從儲存服務讀回來的照片內容，保留檔名（照片檢查結果會顯示檔名）。"""

    def __new__(cls, data: bytes, name: str):
        obj = super().__new__(cls, data)
        obj.name = name
        return obj


ImageSource = Union[Path, NamedImage]


class VisionProvider(Protocol):
    name: str

    def analyze(self, images: list[ImageSource], context: dict) -> VisionResult: ...


def _open(src: ImageSource):
    """照片可以是檔案路徑，或從儲存服務（例如 Supabase Storage）讀回來的位元組。"""
    return Image.open(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src)


def photo_quality(path: ImageSource) -> PhotoCheck:
    """真實計算的照片品質檢查（非 AI）。"""
    with _open(path) as im:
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


def basic_retake_suggestions(checks: list[PhotoCheck]) -> list[str]:
    """依實際計算的照片數量與品質給補拍建議（非 AI，不涉及商品內容判斷）。"""
    out = []
    bad = [c.file for c in checks if c.issues]
    if bad:
        out.append(f"有 {len(bad)} 張照片品質不佳（偏暗、過曝、模糊或解析度低），建議重拍")
    if len(checks) < 3:
        out.append("建議至少拍 3 張：正面、側面，以及瑕疵或銘牌（品牌／型號標示）特寫")
    return out


class DemoVisionProvider:
    """Demo：不呼叫任何 AI 模型。只做照片品質檢查，不產生任何商品辨識、瑕疵或新舊程度判斷。"""
    name = "demo-photo-check"

    def analyze(self, images: list[ImageSource], context: dict) -> VisionResult:
        checks = [photo_quality(p) for p in images]
        return VisionResult(
            provider=self.name, is_demo=True, photo_checks=checks, retake_suggestions=basic_retake_suggestions(checks),
            notes=["Demo 模式：尚未連接 AI 視覺服務，未進行商品辨識、瑕疵或外觀評級。",
                   "以上僅為照片品質檢查（解析度、亮度、清晰度），請自行填寫商品資訊並如實評估外觀。"],
        )


class _ClaudeVisionOutput(BaseModel):
    category_guess: Optional[Literal["mini_fridge", "dehumidifier", "fan", "storage", "storage_box", "hanger",
                                    "kitchenware", "bedding", "other"]]
    detected_type: Optional[str]
    product_name: Optional[str]
    brand: Optional[str]
    model_number: Optional[str]
    recognition_confidence: Literal["high", "medium", "low"]
    condition_grade: Optional[Literal["like_new", "good", "fair", "poor"]]
    condition_notes: str
    defects: List[str]
    retake_suggestions: List[str]


CLAUDE_SYSTEM = """你是政大宿舍二手物平台的商品辨識與外觀品管助理。你會看到賣家上傳的商品照片。
請只根據照片中「看得到」的內容回答，使用繁體中文；你的結果只是建議，賣家會檢查修改，最後由工作人員人工品管。

商品辨識：
- category_guess：從 mini_fridge(小冰箱)、dehumidifier(除濕機)、fan(電風扇)、storage(整理櫃)、storage_box(收納箱)、
  hanger(衣架)、kitchenware(廚具)、bedding(寢具)、other 中選一個；看不出來就填 null。
- detected_type：簡短描述商品類型，例如「直立式電風扇」。
- product_name：適合當刊登標題的簡短商品名稱（15 字內）；看不出是什麼就填 null。
- brand：只有照片中清楚看得到品牌文字或標誌時才填，否則填 null。不要從外型推測品牌。
- model_number：只有照片中清楚看得到型號文字時才照抄，否則填 null。
- recognition_confidence：你對以上辨識的把握程度 high / medium / low。

外觀評級（只看外觀）：
- condition_grade：like_new（近全新、幾乎無使用痕跡）、good（輕微使用痕跡）、fair（明顯刮痕或髒污）、
  poor（嚴重破損、髒污或缺件，不適合出售）；照片不足以判斷時填 null。
- condition_notes：一兩句說明判斷依據。
- defects：列出照片中清楚可見的刮痕、髒污、破損、變色、缺件等；看不到就回傳空陣列，不要猜測。
- retake_suggestions：若照片模糊、角度不足、看不到瑕疵處或銘牌，列出具體的補拍建議；不需要就回傳空陣列。

嚴格禁止：判斷或暗示電器能否正常運作。電器功能只能由實際通電測試確認，與照片無關。"""


class ClaudeVisionProvider:
    name = "claude-opus-5-5"

    def analyze(self, images: list[ImageSource], context: dict) -> VisionResult:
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
        return claude_result(self.name, resp.parsed_output, checks)


def _clean(v: Optional[str], limit: int) -> Optional[str]:
    v = (v or "").strip()
    return v[:limit] if v else None


def claude_result(provider: str, out: _ClaudeVisionOutput, checks: list[PhotoCheck]) -> VisionResult:
    """把模型輸出整理成 VisionResult；評級對應的星數與捐贈建議由程式決定，不由模型自由填寫。"""
    grade = out.condition_grade
    retake = basic_retake_suggestions(checks) + [r.strip() for r in out.retake_suggestions if r.strip()][:4]
    return VisionResult(
        provider=provider, is_demo=False,
        category_guess=out.category_guess, detected_type=_clean(out.detected_type, 40),
        product_name=_clean(out.product_name, 60), brand=_clean(out.brand, 60),
        model_number=_clean(out.model_number, 60), recognition_confidence=out.recognition_confidence,
        condition_grade=grade, condition_suggestion=CONDITION_GRADES[grade][2] if grade else None,
        condition_notes=out.condition_notes.strip(), defects=[d.strip() for d in out.defects if d.strip()][:10],
        recommend_donation=grade == "poor", photo_checks=checks, retake_suggestions=retake,
        notes=["AI 建議僅供參考，請確認後再送出；最終品管由工作人員人工確認。",
               "AI 不會從照片判定電器功能，功能狀態以入庫實際測試為準。"],
    )


def _jpeg_b64(path: ImageSource) -> str:
    with _open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((1568, 1568))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
    return base64.standard_b64encode(buf.getvalue()).decode()


def get_vision_provider() -> VisionProvider:
    if AI_PROVIDER == "claude":
        return ClaudeVisionProvider()
    return DemoVisionProvider()
