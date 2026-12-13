"""Supabase Storage 模式（Vercel 部署用）：用本機的模擬 Supabase Storage 伺服器測試真正的 HTTP 呼叫。

- 商品照片存到公開 bucket，商品資料的照片網址直接指向 Supabase
- 測量照片存到私有 bucket，只能透過後端 API（有權限檢查）讀取
- 影片由瀏覽器直接上傳（一次性上傳網址），後端確認存在且大小在上限內才登記
- 每個需要權限的請求都帶 apikey 與 Authorization（服務金鑰），一次性上傳網址不需要
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import pytest

from backend import storage as storage_mod
from conftest import login, png_bytes, publish
from test_dimensions import _bare_listing, _confirm_desc
from test_photo_measure import _payload, _post

KEY = "test-service-role-key"


class FakeSupabase:
    def __init__(self):
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}
        self.tokens: dict[str, tuple[str, str]] = {}
        self.unauthorized: list[str] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, status, body=b"", ctype="application/json", length=None):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body) if length is None else length))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _authed(self):
                ok = self.headers.get("apikey") == KEY and self.headers.get("Authorization") == f"Bearer {KEY}"
                if not ok:
                    fake.unauthorized.append(f"{self.command} {self.path}")
                    self._send(400, b'{"statusCode":"403","error":"Unauthorized"}')
                return ok

            def _route(self):
                u = urlparse(self.path)
                parts = [unquote(p) for p in u.path.split("/")]
                # /storage/v1/object/<...>
                assert parts[1:4] == ["storage", "v1", "object"], self.path
                return parts[4:], u.query

            def _body(self):
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _missing(self):
                # 與 Supabase 相同：找不到物件時回 400 + not_found
                self._send(400, b'{"statusCode":"404","error":"not_found","message":"Object not found"}')

            def do_POST(self):
                rest, _ = self._route()
                if rest[:2] == ["upload", "sign"]:
                    if not self._authed():
                        return
                    bucket, name = rest[2], "/".join(rest[3:])
                    token = f"tok{len(fake.tokens)}"
                    fake.tokens[token] = (bucket, name)
                    self._body()
                    return self._send(200, json.dumps({"url": f"/object/upload/sign/{bucket}/{name}?token={token}"}).encode())
                if not self._authed():
                    return
                bucket, name = rest[0], "/".join(rest[1:])
                data = self._body()
                if (bucket, name) in fake.objects and self.headers.get("x-upsert") != "true":
                    return self._send(400, b'{"statusCode":"409","error":"Duplicate"}')
                fake.objects[(bucket, name)] = (data, self.headers.get("Content-Type", ""))
                self._send(200, json.dumps({"Key": f"{bucket}/{name}"}).encode())

            def do_PUT(self):
                rest, query = self._route()
                assert rest[:2] == ["upload", "sign"], self.path
                token = query.split("token=")[-1]
                target = fake.tokens.pop(token, None)
                if target != (rest[2], "/".join(rest[3:])):
                    return self._send(400, b'{"error":"invalid token"}')
                fake.objects[target] = (self._body(), self.headers.get("Content-Type", ""))
                self._send(200, b"{}")

            def do_GET(self):
                rest, _ = self._route()
                if rest[0] == "public":
                    obj = fake.objects.get((rest[1], "/".join(rest[2:])))
                    return self._send(200, obj[0], obj[1]) if obj and rest[1] == "item-photos" else self._missing()
                assert rest[0] == "authenticated", self.path
                if not self._authed():
                    return
                obj = fake.objects.get((rest[1], "/".join(rest[2:])))
                return self._send(200, obj[0], obj[1]) if obj else self._missing()

            def do_HEAD(self):
                rest, _ = self._route()
                assert rest[0] == "authenticated", self.path
                if not self._authed():
                    return
                obj = fake.objects.get((rest[1], "/".join(rest[2:])))
                return self._send(200, ctype=obj[1], length=len(obj[0])) if obj else self._send(404)

            def do_DELETE(self):
                rest, _ = self._route()
                if not self._authed():
                    return
                fake.objects.pop((rest[0], "/".join(rest[1:])), None)
                self._send(200, b"{}")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def names(self, bucket):
        return {n for b, n in self.objects if b == bucket}


@pytest.fixture
def supa(monkeypatch):
    fake = FakeSupabase()
    monkeypatch.setenv("SUPABASE_URL", fake.url)
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", KEY)
    storage_mod.get_storage.cache_clear()
    yield fake
    fake.server.shutdown()
    storage_mod.get_storage.cache_clear()


def test_storage_uses_supabase_only_when_fully_configured(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)
    storage_mod.get_storage.cache_clear()
    try:
        assert isinstance(storage_mod.get_storage(), storage_mod.LocalStorage)
        monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", KEY)
        storage_mod.get_storage.cache_clear()
        s = storage_mod.get_storage()
        assert isinstance(s, storage_mod.SupabaseStorage)
        assert s.public_url("a b.jpg") == "https://example.supabase.co/storage/v1/object/public/item-photos/a%20b.jpg"
    finally:
        storage_mod.get_storage.cache_clear()


def test_supabase_storage_roundtrip(supa):
    s = storage_mod.get_storage()
    s.put(storage_mod.MEASURE, "x.jpg", b"secret", "image/jpeg")
    assert supa.objects[("measure-photos", "x.jpg")] == (b"secret", "image/jpeg")
    assert s.get(storage_mod.MEASURE, "x.jpg") == b"secret"
    assert s.size(storage_mod.MEASURE, "x.jpg") == 6
    assert s.get(storage_mod.MEASURE, "nope.jpg") is None and s.size(storage_mod.MEASURE, "nope.jpg") is None
    s.delete(storage_mod.MEASURE, "x.jpg")
    assert s.get(storage_mod.MEASURE, "x.jpg") is None
    with pytest.raises(storage_mod.StorageError):  # 金鑰錯誤時不會默默成功
        storage_mod.SupabaseStorage(supa.url, "wrong", "item-photos", "measure-photos").put(
            storage_mod.PHOTOS, "y.jpg", b"1", "image/jpeg")
    assert supa.unauthorized


def test_photos_go_to_public_bucket(client, H, supa):
    h = H["seller"]
    iid = _bare_listing(client, h, title="雲端照片")
    before = {p["id"] for p in client.get(f"/api/items/{iid}", headers=h).json()["photos"]}
    r = client.post(f"/api/seller/items/{iid}/photos", headers=h, files={"file": ("a.png", png_bytes(), "image/png")},
                    data={"kind": "photo"})
    assert r.status_code == 200, r.text
    assert all(p["url"].startswith(supa.url) for p in r.json()["photos"])
    added = [p for p in r.json()["photos"] if p["id"] not in before]
    assert len(added) == 1
    name = added[0]["url"].rsplit("/", 1)[1]
    assert name in supa.names("item-photos")
    assert added[0]["url"] == f"{supa.url}/storage/v1/object/public/item-photos/{name}"
    # AI 分析從 Supabase 讀回照片
    a = client.post(f"/api/seller/items/{iid}/ai/analyze", headers=h)
    assert a.status_code == 200, a.text
    assert any(c["file"] == name for c in a.json()["photo_checks"])
    # 刪除照片時，Supabase 上的檔案也一起刪除
    d = client.delete(f"/api/seller/items/{iid}/photos/{added[0]['id']}", headers=h)
    assert d.status_code == 200 and name not in supa.names("item-photos")
    assert not supa.unauthorized


def test_bad_image_is_not_stored(client, H, supa):
    h = H["seller"]
    iid = _bare_listing(client, h, title="壞掉的圖")
    stored = set(supa.names("item-photos"))
    r = client.post(f"/api/seller/items/{iid}/photos", headers=h, files={"file": ("a.png", b"not an image", "image/png")},
                    data={"kind": "photo"})
    assert r.status_code == 400 and supa.names("item-photos") == stored


def test_measure_photos_go_to_private_bucket(client, H, supa):
    h = H["seller"]
    iid = _bare_listing(client, h, title="雲端測量")
    client.put(f"/api/seller/items/{iid}/dimensions/method", headers=h, json={"method": "mobile_photo"})
    r = _post(client, h, iid, _payload())
    assert r.status_code == 200, r.text
    stored = supa.names("measure-photos")
    assert len(stored) == 2 and not (stored & supa.names("item-photos"))
    _confirm_desc(client, h, iid)
    publish(client, iid, h)
    ref = client.get(f"/api/items/{iid}", headers=H["staff"]).json()["ai_reference"]["photo"]
    name, url = ref["photos"][0]["file"], ref["photos"][0]["url"]
    assert name in stored
    got = client.get(url, headers=h)
    assert got.status_code == 200 and got.content == supa.objects[("measure-photos", name)][0]
    assert got.headers["content-type"] == "image/jpeg"
    assert client.get(url, headers=H["buyer"]).status_code == 404
    # 私有 bucket：公開網址拿不到
    assert supa.objects and ("measure-photos", name) in supa.objects
    assert not supa.unauthorized


def _video_upload(client, h, iid, data: bytes, ctype="video/mp4"):
    import urllib.request
    r = client.post(f"/api/seller/items/{iid}/videos/upload-url", headers=h, json={"content_type": ctype, "size": len(data)})
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["direct"] is True and info["upload_url"].startswith(f"{client_base(info)}")
    req = urllib.request.Request(info["upload_url"], data=data, method="PUT", headers={"Content-Type": ctype})
    with urllib.request.urlopen(req) as resp:  # 模擬瀏覽器直接上傳到 Supabase（不帶服務金鑰）
        assert resp.status == 200
    return info["name"]


def client_base(info):
    return info["upload_url"].split("/storage/v1/")[0]


def test_video_direct_upload(client, H, supa, monkeypatch):
    h = H["seller"]
    iid = _bare_listing(client, h, title="雲端影片")
    name = _video_upload(client, h, iid, b"\x00" * 1000)
    assert name.startswith(f"{iid}-v-") and name in supa.names("item-photos")
    done = client.post(f"/api/seller/items/{iid}/videos/complete", headers=h, json={"name": name})
    assert done.status_code == 200, done.text
    vids = [p for p in done.json()["photos"] if p["kind"] == "video"]
    assert len(vids) == 1 and vids[0]["url"].endswith(name)
    # 重複送出不會重複登記
    again = client.post(f"/api/seller/items/{iid}/videos/complete", headers=h, json={"name": name})
    assert len([p for p in again.json()["photos"] if p["kind"] == "video"]) == 1

    # 不屬於這件商品、或沒有真的上傳的檔名都會被拒絕
    other = _bare_listing(client, h, title="別的商品")
    assert client.post(f"/api/seller/items/{other}/videos/complete", headers=h, json={"name": name}).status_code == 400
    fake = f"{iid}-v-{'0' * 32}.mp4"
    assert client.post(f"/api/seller/items/{iid}/videos/complete", headers=h, json={"name": fake}).status_code == 400
    # 其他賣家不能替這件商品建立上傳網址
    assert client.post(f"/api/seller/items/{iid}/videos/upload-url", headers=login(client, "seller.other@g.nccu.edu.tw"),
                       json={"content_type": "video/mp4", "size": 10}).status_code == 404

    # 格式或宣告的大小不符
    assert client.post(f"/api/seller/items/{iid}/videos/upload-url", headers=h,
                       json={"content_type": "image/png", "size": 10}).status_code == 400
    assert client.post(f"/api/seller/items/{iid}/videos/upload-url", headers=h,
                       json={"content_type": "video/mp4", "size": 999 * 1024 * 1024}).status_code == 400

    # 實際上傳的檔案超過上限（瀏覽器謊報大小）：拒絕並刪除
    from backend.routers import seller
    monkeypatch.setattr(seller, "MAX_VIDEO_BYTES", 2000)
    big = _video_upload(client, h, iid, b"\x00" * 1500)
    supa.objects[("item-photos", big)] = (b"\x00" * 5000, "video/mp4")
    r = client.post(f"/api/seller/items/{iid}/videos/complete", headers=h, json={"name": big})
    assert r.status_code == 400 and big not in supa.names("item-photos")

    # 每件商品最多 2 支影片
    second = _video_upload(client, h, iid, b"\x00" * 100)
    assert client.post(f"/api/seller/items/{iid}/videos/complete", headers=h, json={"name": second}).status_code == 200
    assert client.post(f"/api/seller/items/{iid}/videos/upload-url", headers=h,
                       json={"content_type": "video/mp4", "size": 10}).status_code == 400
    assert not supa.unauthorized


def test_local_mode_reports_no_direct_upload(client, H):
    storage_mod.get_storage.cache_clear()
    h = H["seller"]
    iid = _bare_listing(client, h, title="本機影片")
    r = client.post(f"/api/seller/items/{iid}/videos/upload-url", headers=h, json={"content_type": "video/mp4", "size": 10})
    assert r.status_code == 200 and r.json() == {"direct": False}
