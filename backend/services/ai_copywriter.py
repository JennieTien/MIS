"""商品描述生成：可替換的服務介面。

兩種描述：
- 一般描述（write）：客觀整理商品資訊。
- 行銷描述（write_marketing）：親切的銷售口吻，依商品類別描述宿舍使用情境；
  擺放位置只依實際長寬高推算（placement_hints），不推薦明顯放不下的位置。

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


# ---------------------------------------------------------------- 行銷描述
STORAGE_SLUGS = {"storage", "storage_box"}

# 各類別的宿舍使用情境（只描述「什麼時候用得上」，不宣稱任何規格、功能或效果）
SCENARIO = {
    "storage": "宿舍空間有限，多一個整理櫃，桌面和地板都能清爽不少。",
    "storage_box": "書本、雜物或換季衣物分類裝好，房間看起來整齊許多。",
    "fan": "夏天在宿舍讀書、追劇或午睡時，身邊有一台電風扇會舒服不少。",
    "mini_fridge": "想冰一瓶飲料、留一份早餐或水果時，房間裡就有自己的小冰箱。",
    "dehumidifier": "木柵山區濕氣重，梅雨季或在房間晾衣服的時候，有一台除濕機會更安心。",
    "hanger": "衣櫃裡多幾個衣架，衣服掛起來更整齊、也更好找。",
    "kitchenware": "在宿舍偶爾想自己準備點心或簡單餐點時，就派得上用場。",
    "bedding": "剛入住就能鋪上使用，省去開學採買寢具的時間。",
}
DEFAULT_SCENARIO = "開學入住宿舍就能直接使用，省下採買的時間與花費。"

# 給 AI 的各類別寫作重點（Claude 模式使用）
CATEGORY_GUIDE = {
    "storage": "收納類：說明可收納哪些物品、適合放在哪裡、如何幫忙利用宿舍空間；擺放位置只能使用下方依尺寸計算的建議。",
    "storage_box": "收納類：說明可收納哪些物品、適合放在哪裡、如何幫忙利用宿舍空間；擺放位置只能使用下方依尺寸計算的建議。",
    "fan": "電風扇：描述適合的宿舍使用情境；只能介紹事實清單中有的特色，不得自行加上遙控、定時、擺頭、風速段數等功能。",
    "mini_fridge": "小冰箱：描述適合的擺放情境並依下方尺寸建議做空間規劃；不得宣稱容量、耗電量、冷凍功能或能源效率（除非事實清單有寫）。",
    "dehumidifier": "除濕機：描述適合的使用情境；不得宣稱每日除濕量、水箱容量、適用坪數或乾衣功能（除非事實清單有寫）。",
}
DEFAULT_GUIDE = "依商品類別描述在宿舍生活中的使用情境；不得新增事實清單沒有的功能或規格。"


def _dims(f: dict):
    d = [f.get("length_cm"), f.get("width_cm"), f.get("height_cm")]
    return tuple(float(x) for x in d) if all(d) else None


def placement_hints(slug: str | None, f: dict) -> list[str]:
    """依實際長寬高推算的擺放建議（保守、以「若空間足夠」表達）。沒有完整尺寸時不給任何位置建議。

    參考高度（一般宿舍家具的保守估計）：床底空間約 30 cm、書桌桌面約 75 cm（桌下可用高度約 65 cm）。
    """
    d = _dims(f)
    if not d:
        return []
    l, w, h = d
    foot = max(l, w)
    out = []
    if slug in STORAGE_SLUGS:
        if h <= 30 and foot <= 80:
            out.append(f"高度約 {h:g} cm，如果床底下的空間比這個高，可以推進床底收納，不佔房間地面")
        if h <= 45 and foot <= 45:
            out.append("尺寸小巧，可以放在書桌上或層架上收納常用小物")
        elif h <= 65 and foot <= 50:
            out.append(f"高度約 {h:g} cm，可以放在書桌旁或床邊當邊櫃；若書桌下方空間夠，也能收進桌下")
        elif h <= 90 and foot <= 60:
            out.append("可以放在書桌旁、床邊或衣櫃旁，常用的東西伸手就拿得到")
        elif foot <= 60:
            out.append("屬於直立式收納，適合靠在衣櫃旁或牆邊，善用垂直空間")
        else:
            out.append("體積較大，適合靠牆擺放；預訂前請先量好要放的牆面寬度")
        # 依外部尺寸粗估（櫃子有隔板／抽屜，實際可用空間較小），只建議常見物品，不宣稱容量
        liters = l * w * h / 1000
        if liters <= 15:
            out.append("適合收納文具、保養品、充電線等小東西")
        elif slug == "storage_box" and liters > 60:
            out.append("外箱尺寸較大，適合用來收納換季衣物")
        else:
            out.append("適合分類收納書本、衣物或日常雜物")
    elif slug == "mini_fridge":
        if h <= 65 and foot <= 50:
            out.append(f"高度約 {h:g} cm，若書桌下方空間足夠，可以收在桌下，不佔走道")
        elif h <= 90:
            out.append("可以放在書桌旁或床邊，拿取方便")
        else:
            out.append("機身較高，適合靠牆擺放")
        out.append("擺放時記得預留插座位置")
    elif slug == "fan":
        if h <= 45:
            out.append("體積小巧，可以放在書桌上使用")
        elif h >= 80:
            out.append("可以直接放在地上，擺在床邊或書桌旁")
        else:
            out.append("可以放在地上或矮櫃上，依需要移到書桌旁或床邊")
    elif slug == "dehumidifier":
        out.append("可以放在房間角落或晾衣服的地方附近")
    return out


def marketing_facts(f: dict) -> list[str]:
    facts = collect_facts(f)
    if f.get("seller_description"):
        facts.append(f"賣家撰寫的商品說明：{f['seller_description']}")
    if f.get("is_electric"):
        facts.append("實際功能以入庫時工作人員測試結果為準")
    facts.append("取貨方式：開學 Open Day 在宿舍地下室憑 QR Code 取貨" if f.get("listing_type") != "donate"
                 else "免費捐贈，開學 Open Day 在宿舍地下室憑 QR Code 取貨")
    return facts


class MarketingTemplate:
    """Demo（非 AI）：依類別情境 + 尺寸推算的擺放建議 + 賣家提供的事實組合，不新增任何規格或功能。"""
    name = "template-marketing"

    def write(self, f: dict) -> CopyResult:
        slug = f.get("category_slug")
        title = f.get("title") or "這件商品"
        maker = " ".join(x for x in (f.get("brand"), f.get("model_number")) if x)
        parts = [f"{title}{f'（{maker}）' if maker else ''}——{SCENARIO.get(slug, DEFAULT_SCENARIO)}"]
        hints = placement_hints(slug, f)
        if hints:
            parts.append("；".join(hints) + "。")
        cond = []
        if f.get("usage_period") in USAGE:
            cond.append(USAGE[f["usage_period"]])
        if f.get("seller_condition") in CONDITION:
            cond.append(CONDITION[f["seller_condition"]])
        if cond:
            parts.append("，".join(cond) + "。")
        if f.get("defects_note"):
            parts.append(f"賣家也誠實標註了瑕疵：{f['defects_note'].rstrip('。')}。")
        extras = []
        if f.get("accessories") in ACCESSORIES:
            extras.append(ACCESSORIES[f["accessories"]])
        if f.get("has_manual") is not None:
            extras.append("附說明書" if f["has_manual"] else "無說明書")
        if extras:
            parts.append("、".join(extras) + "。")
        if f.get("is_electric"):
            st = FUNCTION.get(f.get("function_status"))
            parts.append((st + "，" if st else "") + "實際功能以入庫時工作人員測試結果為準。")
        d = _dims(f)
        if d:
            parts.append("尺寸約 {:g}×{:g}×{:g} cm，擺放前先量一下預留的空間喔。".format(*d))
        parts.append("免費送給需要的同學，開學 Open Day 就能帶回宿舍！" if f.get("listing_type") == "donate"
                     else "開學 Open Day 在宿舍地下室就能直接取貨。")
        return CopyResult(provider=self.name, is_demo=True, text="".join(parts), facts=marketing_facts(f))


class ClaudeMarketingCopywriter:
    name = "claude-opus-5-5"

    def write(self, f: dict) -> CopyResult:
        import anthropic

        slug = f.get("category_slug")
        facts = marketing_facts(f)
        hints = placement_hints(slug, f)
        prompt = ("事實清單（只能使用這些資訊）：\n- " + "\n- ".join(facts)
                  + "\n\n類別寫作重點：" + CATEGORY_GUIDE.get(slug, DEFAULT_GUIDE)
                  + ("\n\n依實際尺寸計算的擺放建議（擺放位置只能從這裡挑選，不可推薦其他位置）：\n- " + "\n- ".join(hints)
                     if hints else "\n\n沒有完整尺寸：不要給任何具體擺放位置建議。"))
        client = anthropic.Anthropic()
        resp = client.beta.messages.create(
            model="claude-opus-5-5",
            max_tokens=2000,
            system=("你替大學宿舍二手物平台撰寫「行銷口吻」商品文案，讀者是剛入住宿舍的大學生。"
                    "語氣親切、自然、有吸引力，說明這件商品能為宿舍生活帶來什麼便利，但不可誇大。"
                    "嚴格規則：只能使用事實清單中的資訊；不得新增或推測任何規格、功能、品牌、材質、容量、耗電量、配件或使用效果；"
                    "不確定的就不寫，不可把未確認的資訊寫成事實；瑕疵與功能狀態必須如實保留；資料不足時用保守的描述。"
                    "用繁體中文寫 3–5 句、不超過 250 字，不要使用表情符號、標題或條列。只輸出文案本身。"),
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("AI 服務未回傳描述")
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        return CopyResult(provider=self.name, is_demo=False, text=text, facts=facts + [f"擺放建議：{h}" for h in hints])


def get_marketing_copywriter() -> Copywriter:
    if AI_PROVIDER == "claude":
        return ClaudeMarketingCopywriter()
    return MarketingTemplate()


def get_copywriter() -> Copywriter:
    if AI_PROVIDER == "claude":
        return ClaudeCopywriter()
    return TemplateCopywriter()
