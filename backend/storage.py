"""檔案儲存：商品照片／影片（公開）與拍照測量的照片（私有）。

- 沒有設定 Supabase 時存在本機磁碟（DX_DATA_DIR 底下的 uploads/ 與 measure_photos/），本機、Codespaces、Render 用這個。
- 設定 SUPABASE_URL 與 SUPABASE_SERVICE_ROLE_KEY 後改存 Supabase Storage（Vercel 用這個：函式的磁碟不會保留）：
    DX_STORAGE_PHOTO_BUCKET    公開 bucket，商品照片與影片（預設 item-photos）
    DX_STORAGE_MEASURE_BUCKET  私有 bucket，測量照片可能拍到房間，只透過 API 讀取（預設 measure-photos）
  Vercel 單次請求上限約 4.5 MB，所以影片改由瀏覽器直接上傳到 Supabase（create_upload_url），
  完成後再通知後端登記；照片與測量照片會先在瀏覽器縮小，仍經過後端檢查後才存入。
- SUPABASE_SERVICE_ROLE_KEY 是後端專用的機密金鑰（可繞過權限），只放在伺服器環境變數，絕不送到前端。
"""
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from functools import lru_cache
from pathlib import Path

from .config import MEASURE_DIR, UPLOAD_DIR

log = logging.getLogger("nccu_dorm_market.storage")

PHOTOS = "photos"    # 公開：商品照片與影片
MEASURE = "measure"  # 私有：測量照片


class StorageError(RuntimeError):
    """儲存服務無法完成操作。"""


class LocalStorage:
    direct_upload = False

    def __init__(self, photo_dir: Path = UPLOAD_DIR, measure_dir: Path = MEASURE_DIR):
        self.dirs = {PHOTOS: photo_dir, MEASURE: measure_dir}

    def _path(self, area: str, name: str) -> Path:
        return self.dirs[area] / name

    def put(self, area: str, name: str, data: bytes, content_type: str) -> None:
        self.dirs[area].mkdir(parents=True, exist_ok=True)
        self._path(area, name).write_bytes(data)

    def get(self, area: str, name: str) -> bytes | None:
        p = self._path(area, name)
        return p.read_bytes() if p.is_file() else None

    def delete(self, area: str, name: str) -> None:
        self._path(area, name).unlink(missing_ok=True)

    def public_url(self, name: str) -> str:
        return f"/uploads/{name}"


class SupabaseStorage:
    """透過 Supabase Storage 的 REST API 存取（不需要額外套件）。"""
    direct_upload = True

    def __init__(self, url: str, key: str, photo_bucket: str, measure_bucket: str, timeout: float = 20):
        self.base = url.rstrip("/") + "/storage/v1"
        self.key = key
        self.buckets = {PHOTOS: photo_bucket, MEASURE: measure_bucket}
        self.timeout = timeout

    def _object(self, area: str, name: str, prefix: str = "object") -> str:
        return f"{self.base}/{prefix}/{self.buckets[area]}/{urllib.parse.quote(name)}"

    def _request(self, method: str, url: str, data: bytes | None = None, headers: dict | None = None,
                 auth: bool = True):
        h = dict(headers or {})
        if auth:
            h.update({"apikey": self.key, "Authorization": f"Bearer {self.key}"})
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read(500)
            return exc.code, dict(exc.headers or {}), body
        except OSError as exc:
            log.exception("Supabase Storage request failed: %s %s", method, url.split("?")[0])
            raise StorageError("儲存服務暫時無法連線") from exc

    @staticmethod
    def _missing(status: int, body: bytes) -> bool:
        # Supabase Storage 找不到物件時，有時回 400 並在內容寫 not_found
        return status == 404 or (status == 400 and b"not_found" in body.lower().replace(b" ", b"_"))

    def put(self, area: str, name: str, data: bytes, content_type: str) -> None:
        status, _, body = self._request("POST", self._object(area, name), data,
                                        {"Content-Type": content_type, "x-upsert": "false",
                                         "Cache-Control": "max-age=31536000"})
        if status >= 300:
            log.error("Supabase upload failed: HTTP %s %s", status, body[:300])
            raise StorageError("檔案儲存失敗")

    def get(self, area: str, name: str) -> bytes | None:
        status, _, body = self._request("GET", self._object(area, name, "object/authenticated"))
        if self._missing(status, body):
            return None
        if status >= 300:
            log.error("Supabase download failed: HTTP %s %s", status, body[:300])
            raise StorageError("檔案讀取失敗")
        return body

    def size(self, area: str, name: str) -> int | None:
        """物件大小（位元組）；不存在時回傳 None。"""
        status, headers, body = self._request("HEAD", self._object(area, name, "object/authenticated"))
        if status == 404:
            return None
        length = {k.lower(): v for k, v in headers.items()}.get("content-length")
        if status < 300 and length and length.isdigit():
            return int(length)
        # 拿不到大小（例如不支援 HEAD）時，直接下載一次計算
        data = self.get(area, name)
        return None if data is None else len(data)

    def delete(self, area: str, name: str) -> None:
        status, _, body = self._request("DELETE", self._object(area, name))
        if status >= 300 and not self._missing(status, body):
            log.warning("Supabase delete failed: HTTP %s %s", status, body[:300])

    def public_url(self, name: str) -> str:
        return self._object(PHOTOS, name, "object/public")

    def create_upload_url(self, area: str, name: str) -> str:
        """一次性的上傳網址（約 2 小時有效）：瀏覽器用 PUT 直接把檔案傳到 Supabase，不經過後端。"""
        status, _, body = self._request("POST", self._object(area, name, "object/upload/sign"), b"{}",
                                        {"Content-Type": "application/json"})
        if status >= 300:
            log.error("Supabase signed upload URL failed: HTTP %s %s", status, body[:300])
            raise StorageError("無法建立上傳網址")
        try:
            path = json.loads(body)["url"]  # 形如 /object/upload/sign/<bucket>/<name>?token=...
        except (ValueError, KeyError) as exc:
            raise StorageError("無法建立上傳網址") from exc
        return path if path.startswith("http") else self.base + path


@lru_cache(maxsize=1)
def get_storage() -> LocalStorage | SupabaseStorage:
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if url and key:
        return SupabaseStorage(url, key,
                               os.environ.get("DX_STORAGE_PHOTO_BUCKET", "item-photos").strip() or "item-photos",
                               os.environ.get("DX_STORAGE_MEASURE_BUCKET", "measure-photos").strip() or "measure-photos")
    if url or key:
        log.warning("Set both SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY to use Supabase Storage; using local disk")
    return LocalStorage()
