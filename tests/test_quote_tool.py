import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import quote_tool as qt  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = qt.connect(tmp_path / "test.db")
    qt.load_products(c)
    return c


@pytest.fixture
def req(conn):
    cid = qt.add_customer(conn, "測試客戶")
    rid = qt.add_requirement(conn, cid, "掃描器", quantity=4, min_capacity=100,
                             min_ip_level=5, max_unit_price=15000)
    return cid, rid


def test_load_products_is_repeatable(conn):
    assert qt.load_products(conn) == 7
    assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 7


def test_match_filters_and_sorts_by_price(conn, req):
    skus = [p["sku"] for p in qt.match_products(conn, req[1])]
    assert skus == ["DEMO-SC-200", "DEMO-SC-300"]  # 入門款規格不足，已被排除；便宜的在前


def test_match_respects_budget(conn):
    cid = qt.add_customer(conn, "預算很緊的客戶")
    rid = qt.add_requirement(conn, cid, "掃描器", 1, min_capacity=100, max_unit_price=7000)
    assert [p["sku"] for p in qt.match_products(conn, rid)] == ["DEMO-SC-200"]


def test_match_can_be_empty(conn):
    cid = qt.add_customer(conn, "要求很高的客戶")
    rid = qt.add_requirement(conn, cid, "掃描器", 1, min_capacity=9999)
    assert qt.match_products(conn, rid) == []


def test_calc_totals_rounds_to_whole_dollars():
    items = [{"quantity": 4, "unit_price": 6800}]
    assert qt.calc_totals(items, 5) == (27200, 1360, 1292, 27132)
    assert qt.calc_totals(items, 0) == (27200, 0, 1360, 28560)


def test_create_quote_uses_requirement_quantity(conn, req):
    qid = qt.create_quote(conn, req[1], "DEMO-SC-200", discount_pct=5)
    q, items, totals = qt.get_quote(conn, qid)
    assert items[0]["quantity"] == 4
    assert totals[3] == 27132


def test_quote_rejects_product_not_matching_requirement(conn, req):
    with pytest.raises(qt.QuoteError):
        qt.create_quote(conn, req[1], "DEMO-SC-100")  # 規格不足
    with pytest.raises(qt.QuoteError):
        qt.create_quote(conn, req[1], "DEMO-PR-100")  # 類別不同


def test_quote_rejects_bad_discount(conn, req):
    with pytest.raises(qt.QuoteError):
        qt.create_quote(conn, req[1], "DEMO-SC-200", discount_pct=120)


def test_old_quote_keeps_price_after_product_price_change(conn, req):
    qid = qt.create_quote(conn, req[1], "DEMO-SC-200")
    conn.execute("UPDATE products SET unit_price=9999 WHERE sku='DEMO-SC-200'")
    conn.commit()
    assert qt.get_quote(conn, qid)[1][0]["unit_price"] == 6800


def test_requirement_validation(conn):
    cid = qt.add_customer(conn, "客戶")
    with pytest.raises(qt.QuoteError):
        qt.add_requirement(conn, cid, "掃描器", quantity=0)
    with pytest.raises(qt.QuoteError):
        qt.add_requirement(conn, 999, "掃描器", quantity=1)
    with pytest.raises(qt.QuoteError):
        qt.add_customer(conn, "   ")


def test_export_xlsx_has_formulas_and_values(conn, req, tmp_path):
    qid = qt.create_quote(conn, req[1], "DEMO-SC-200", discount_pct=5)
    path = qt.export_quote_xlsx(conn, qid, tmp_path / "q.xlsx")
    ws = load_workbook(path)["報價單"]
    assert ws["A6"].value == "DEMO-SC-200"
    assert ws["E6"].value == "=C6*D6"          # 小計是公式
    assert ws["E11"].value == "=E8+E9+E10"     # 總計是公式


def test_followups_due_filter(conn):
    cid = qt.add_customer(conn, "客戶")
    qt.add_followup(conn, cid, "寄報價單", next_action_date="2026-12-15")
    qt.add_followup(conn, cid, "月底再問", next_action_date="2026-12-30")
    qt.add_followup(conn, cid, "只是記錄")
    assert [f["note"] for f in qt.list_followups(conn, due_by="2026-12-20")] == ["寄報價單"]
    assert len(qt.list_followups(conn, customer_id=cid)) == 3
    with pytest.raises(qt.QuoteError):
        qt.add_followup(conn, cid, "  ")
