"""首頁總覽與商品列表的查詢次數上限。

Vercel + Supabase 上每次查詢都要等一趟資料庫來回（約 70–120 ms），
所以這兩個最常被打開的 API 不能隨商品數增加而多查（N+1）。"""
import re

from backend.settings_store import SETTING_SPECS, all_settings, get_setting


def _queries(resp) -> int:
    return int(re.search(r'db;desc="(\d+) queries"', resp.headers["server-timing"]).group(1))


def test_overview_query_count(client):
    r = client.get("/api/overview")
    assert r.status_code == 200
    assert _queries(r) <= 5


def test_item_list_query_count_does_not_grow_with_items(client, H):
    r = client.get("/api/items")
    assert r.status_code == 200 and len(r.json()) >= 3
    assert _queries(r) <= 5
    # 登入後多出的是驗證登入本身的查詢，仍不隨商品數增加
    for who in ("buyer", "staff", "seller"):
        r = client.get("/api/items", headers=H[who])
        assert r.status_code == 200
        assert _queries(r) <= 8, who


def test_all_settings_matches_get_setting(client):
    from backend.database import SessionLocal
    with SessionLocal() as db:
        s = all_settings(db)
        assert set(s) == set(SETTING_SPECS)
        for k in SETTING_SPECS:
            assert s[k] == get_setting(db, k), k
