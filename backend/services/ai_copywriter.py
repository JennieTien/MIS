"""商品描述生成：可替換的服務介面。

TemplateCopywriter（預設，Demo）：不是 AI，只依賣家的按鈕式問答「組合」文字，不新增任何未提供的資訊。
ClaudeCopywriter（DX_AI_PROVIDER=claude）：在同樣的事實範圍內潤飾文字，禁止新增功能或規格。
兩者都只產生草稿，賣家必須編輯／確認後才能送出刊登。
"""
from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel

from ..config import AI_PROVIDER

USAGE = {"lt1": "使用不到一年", "1to2": "使用約 1–2 年", "gt2": "使用 2 年以上"}
ACCESSORIES = {"full": "配件完整", "partial": "附部分配件", "none": "未附配件"}
FUNCTION = {"normal": "賣家表示功能正常", "partial": "賣家表示部分功能異常", "not_tested": "尚未測試功能"}
CONDITION = {5: "外觀近全新", 4: "外觀良好，僅有輕微使用痕跡", 3: "外觀有明顯使用痕跡", 2: "外觀有較多瑕疵", 1: "外觀磨損嚴重"}


class CopyResult(BaseModel):
    provider: str
    is_demo: bool
    text: str
    facts: list[str]


class Copywriter(Protocol):
    name: str

    def write(self, facts: dict) -> CopyResult: ...


def collect_facts(f: dict) -> list[str]:
    """把賣家實際提供的資訊整理成事實清單；生成文字只能使用這些事實。"""
    out = []
    if f.get("title"):
        out.append(f"商品：{f['title']}")
    if f.get("category"):
        out.append(f"類別：{f['category']}")
    if f.get("brand"):
        out.append(f"品牌：{f['brand']}")
    if f.get("model_number"):
        out.append(f"型號：{f['model_number']}")
    if f.get("usage_period") in USAGE:
        out.append(USAGE[f["usage_period"]])
    if f.get("seller_condition") in CONDITION:
        out.append(CONDITION[f["seller_condition"]])
    if f.get("defects_note"):
        out.append(f"瑕疵說明：{f['defects_note']}")
    if f.get("has_manual") is not None:
        out.append("附說明書" if f["has_manual"] else "無說明書")
    if f.get("accessories") in ACCESSORIES:
        out.append(ACCESSORIES[f["accessories"]])
    if f.get("is_electric") and f.get("function_status") in FUNCTION:
        out.append(FUNCTION[f["function_status"]])
    dims = [f.get("length_cm"), f.get("width_cm"), f.get("height_cm")]
    if all(dims):
        out.append("尺寸約 {:g}×{:g}×{:g} cm（長×寬×高）".format(*dims))
    return out


class TemplateCopywriter:
    name = "template"

    def write(self, f: dict) -> CopyResult:
        facts = collect_facts(f)
        parts = []
        head = f.get("title") or "此商品"
        maker = " ".join(x for x in (f.get("brand"), f.get("model_number")) if x)
        if maker:
            head += f"（{maker}）"
        if f.get("usage_period") in USAGE:
            parts.append(f"{head}，{USAGE[f['usage_period']]}。")
        else:
            parts.append(f"{head}。")
        if f.get("seller_condition") in CONDITION:
            s = CONDITION[f["seller_condition"]]
            if f.get("defects_note"):
                s += f"，{f['defects_note'].rstrip('。')}"
            parts.append(s + "。")
        extras = []
        if f.get("has_manual") is not None:
            extras.append("附說明書" if f["has_manual"] else "無說明書")
        if f.get("accessories") in ACCESSORIES:
            extras.append(ACCESSORIES[f["accessories"]])
        if extras:
            parts.append("、".join(extras) + "。")
        if f.get("is_electric") and f.get("function_status") in FUNCTION:
            parts.append(FUNCTION[f["function_status"]] + "，實際功能以入庫時工作人員測試結果為準。")
        dims = [f.get("length_cm"), f.get("width_cm"), f.get("height_cm")]
        if all(dims):
            parts.append("尺寸約 {:g}×{:g}×{:g} cm。".format(*dims))
        if f.get("listing_type") == "donate":
            parts.append("免費捐贈給需要的同學。")
        return CopyResult(provider=self.name, is_demo=True, text="".join(parts), facts=facts)


class ClaudeCopywriter:
    name = "claude-opus-5-5"

    def write(self, f: dict) -> CopyResult:
        import anthropic

        facts = collect_facts(f)
        if f.get("is_electric"):
            facts.append("實際功能以入庫時工作人員測試結果為準")
        client = anthropic.Anthropic()
        resp = client.beta.messages.create(
            model="claude-opus-5-5",
            max_tokens=2000,
            system=("你替大學宿舍二手物平台撰寫商品描述。只能使用使用者提供的事實清單，"
                    "不得新增任何功能、規格、品牌、年份或優點；不確定的就不寫。"
                    "用繁體中文寫 2–4 句自然、客觀、簡潔的描述，不要使用表情符號或誇大字眼。只輸出描述本身。"),
            messages=[{"role": "user", "content": "事實清單：\n- " + "\n- ".join(facts)}],
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("AI 服務未回傳描述")
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        return CopyResult(provider=self.name, is_demo=False, text=text, facts=facts)


def get_copywriter() -> Copywriter:
    if AI_PROVIDER == "claude":
        return ClaudeCopywriter()
    return TemplateCopywriter()
