"""Gate Access Service：倉庫入口閘門控制。

閘門只在 QR Code 入庫報到「驗證成功、且紀錄已寫入資料庫」之後才會被要求開啟；
驗證失敗一律不呼叫 open()。每一次掃描（成功或失敗）都會寫入 gate_access_logs。

目前提供的控制器：
- MockGateController（預設）：模擬閘門 Demo，只在畫面上顯示「閘門已開啟」，
  沒有連接任何實體設備。介面與紀錄都會清楚標示「Mock Gate Demo」。

接上實體閘門時：實作 GateController（open() 回傳 GateResult），在 CONTROLLERS 註冊，
並以環境變數 DX_GATE_CONTROLLER 指定。目前尚未串接任何實體閘門，也沒有經過實機測試；
若設定了不存在的控制器，系統會使用 UnconfiguredGateController：一律不開門並回報錯誤，
避免誤以為閘門已開啟。
"""
import os
from dataclasses import dataclass


@dataclass
class GateResult:
    opened: bool
    message: str


class GateController:
    name = "base"
    is_mock = False
    label = ""

    def open(self, gate_id: str) -> GateResult:  # pragma: no cover - 介面
        raise NotImplementedError


class MockGateController(GateController):
    name = "mock"
    is_mock = True
    label = "Mock Gate Demo（模擬閘門，未連接實體設備）"

    def open(self, gate_id: str) -> GateResult:
        return GateResult(True, "模擬閘門已開啟（Demo，未控制任何實體閘門）")


class UnconfiguredGateController(GateController):
    name = "unconfigured"
    is_mock = False
    label = "尚未設定閘門控制器"

    def __init__(self, requested: str):
        self.requested = requested

    def open(self, gate_id: str) -> GateResult:
        return GateResult(False, f"閘門控制器「{self.requested}」尚未實作，閘門未開啟，請工作人員手動放行")


CONTROLLERS: dict[str, type[GateController]] = {"mock": MockGateController}


def gate_id() -> str:
    return os.environ.get("DX_GATE_ID", "WH-MAIN")


def get_controller() -> GateController:
    name = os.environ.get("DX_GATE_CONTROLLER", "mock").strip() or "mock"
    cls = CONTROLLERS.get(name)
    return cls() if cls else UnconfiguredGateController(name)


def info() -> dict:
    c = get_controller()
    return {"controller": c.name, "is_mock": c.is_mock, "label": c.label, "gate_id": gate_id()}
