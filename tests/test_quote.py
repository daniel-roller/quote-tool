import io
import sqlite3

import pytest
from openpyxl import load_workbook

import quote as qt


@pytest.fixture
def db():
    d = qt.connect(":memory:")
    qt.add_product(d, "A", "筆電甲", "筆電", "i5 16GB", 20000, 17000)
    qt.add_product(d, "B", "筆電乙", "筆電", "i7 16GB", 30000, 25000)
    return d


@pytest.fixture
def need(db):
    return qt.add_need(db, "虛構公司", "筆電", "16gb", 100000, 3)


def test_need_is_saved(db, need):
    assert qt.list_needs(db)[0]["customer"] == "虛構公司"


def test_need_rejects_bad_input(db):
    for args in [(" ", "筆電", "", 100, 1), ("甲", "筆電", "", 0, 1), ("甲", "筆電", "", 100, 0)]:
        with pytest.raises(ValueError):
            qt.add_need(db, *args)


def test_match_respects_budget_with_tax(db, need):
    # B 三台含稅 94500，A 三台含稅 63000
    assert [p["sku"] for p in qt.match_products(db, need)] == ["A", "B"]
    tight = qt.add_need(db, "甲", "筆電", "", 90000, 3)
    assert [p["sku"] for p in qt.match_products(db, tight)] == ["A"]


def test_match_requires_all_keywords(db):
    n = qt.add_need(db, "甲", "筆電", "I7 16GB", 100000, 1)
    assert [p["sku"] for p in qt.match_products(db, n)] == ["B"]


def test_totals(db):
    t = qt.totals([(20000, 17000, 3)], 10)
    assert t == {"subtotal": 54000, "tax": 2700, "total": 56700, "profit": 3000}


def test_discount_limit(db):
    for bad in (-1, 31):
        with pytest.raises(ValueError):
            qt.totals([(100, 50, 1)], bad)


def test_old_quote_keeps_old_price(db, need):
    qid = qt.create_quote(db, need, [(1, 3)])
    qt.set_price(db, 1, 99999)
    assert qt.get_quote(db, qid)["subtotal"] == 60000


def test_failed_quote_saves_nothing(db, need):
    with pytest.raises(ValueError):
        qt.create_quote(db, need, [(1, 1), (999, 1)])
    assert qt.list_quotes(db) == []


def test_customer_file_hides_cost_and_profit(db, need):
    text = qt.customer_csv(qt.get_quote(db, qt.create_quote(db, need, [(1, 3)])))
    assert "17000" not in text and "毛利" not in text and "成本" not in text


def test_customer_file_blocks_excel_formula(db):
    n = qt.add_need(db, "=1+1", "筆電", "", 100000, 1)
    text = qt.customer_csv(qt.get_quote(db, qt.create_quote(db, n, [(1, 1)])))
    assert "\"'=1+1\"" in text


def test_followup_updates_status(db, need):
    qid = qt.create_quote(db, need, [(1, 1)])
    qt.add_followup(db, qid, "客戶考慮中", "追蹤中", "2027-01-10")
    assert qt.get_quote(db, qid)["status"] == "追蹤中"
    with pytest.raises(ValueError):
        qt.add_followup(db, qid, " ", "追蹤中")


def test_due_list_skips_closed_quotes(db, need):
    qid = qt.create_quote(db, need, [(1, 1)])
    qt.add_followup(db, qid, "再聯絡", "追蹤中", "2027-01-10")
    assert qt.due_followups(db, "2027-01-09") == []
    assert len(qt.due_followups(db, "2027-01-10")) == 1
    qt.add_followup(db, qid, "不買了", "未成交", "2027-01-10", "價格")
    assert qt.due_followups(db, "2027-01-10") == []


def test_ship_deducts_every_item_once(db, need):
    qt.stock_in(db, 1, 5)
    qt.stock_in(db, 2, 5)
    qid = qt.create_quote(db, need, [(1, 2), (2, 3)])
    qt.ship(db, qid)
    assert (qt.stock(db, 1), qt.stock(db, 2)) == (3, 2)
    assert qt.get_quote(db, qid)["status"] == "成交"
    with pytest.raises(ValueError):
        qt.ship(db, qid)
    assert qt.stock(db, 1) == 3


def test_ship_is_all_or_nothing(db, need):
    qt.stock_in(db, 1, 5)
    qid = qt.create_quote(db, need, [(1, 2), (2, 1)])  # 第二項沒有庫存
    with pytest.raises(ValueError):
        qt.ship(db, qid)
    assert qt.stock(db, 1) == 5
    assert qt.get_quote(db, qid)["status"] == "已報價"


def _sheet(quote, results):
    """results=True 讀算好的結果，False 讀公式。"""
    return load_workbook(io.BytesIO(qt.customer_xlsx(quote)), data_only=results).active


def test_excel_amounts_match_totals(db, need):
    q = qt.get_quote(db, qt.create_quote(db, need, [(1, 3), (2, 1)], 7))
    values, formulas = _sheet(q, True), _sheet(q, False)
    assert [values[f"E{r}"].value for r in range(9, 16)] == [
        60000, 30000, 90000, 7, q["subtotal"], q["tax"], q["total"]]
    assert [formulas[f"E{r}"].value for r in range(9, 16)] == [
        "=C9*D9", "=C10*D10", "=SUM(E9:E10)", 7,
        "=ROUND(E11*(100-E12)/100,0)", "=ROUND(E13*5/100,0)", "=E13+E14"]


def test_excel_hides_cost_and_blocks_formula(db):
    n = qt.add_need(db, "=1+1", "筆電", "", 100000, 1)
    sheet = _sheet(qt.get_quote(db, qt.create_quote(db, n, [(1, 1)])), False)
    assert (sheet["B4"].value, sheet["B4"].data_type) == ("=1+1", "s")  # s 代表純文字
    text = " ".join(str(c.value) for row in sheet.iter_rows() for c in row)
    assert "17000" not in text and "毛利" not in text and "成本" not in text


def test_valid_until_is_30_days_later():
    assert qt.valid_until({"created_at": "2026-12-25"}) == "2027-01-24"


def test_summary_without_closed_quotes(db, need):
    qt.create_quote(db, need, [(1, 1)])
    assert qt.summary(db)["win_rate"] is None


def test_summary_counts_only_won_money(db, need):
    qt.stock_in(db, 1, 5)
    won, lost, _open = [qt.create_quote(db, need, [(1, 1)]) for _ in range(3)]
    qt.ship(db, won)
    qt.add_followup(db, lost, "太貴", "未成交", lost_reason="價格")
    s = qt.summary(db)
    assert (s["win_rate"], s["revenue"], s["profit"]) == (0.5, 20000, 3000)
    assert s["counts"] == {"已報價": 1, "追蹤中": 0, "成交": 1, "未成交": 1}
    assert s["lost_reasons"]["價格"] == 1


def test_lost_quote_needs_reason_and_stays_closed(db, need):
    qid = qt.create_quote(db, need, [(1, 1)])
    with pytest.raises(ValueError):
        qt.add_followup(db, qid, "不買了", "未成交")
    assert qt.get_quote(db, qid)["status"] == "已報價"
    qt.add_followup(db, qid, "不買了", "未成交", lost_reason="交期")
    with pytest.raises(ValueError):
        qt.add_followup(db, qid, "又想買了", "追蹤中")


def test_old_database_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.executescript("""
        CREATE TABLE quotes (id INTEGER PRIMARY KEY, need_id INTEGER NOT NULL,
            discount INTEGER NOT NULL, status TEXT NOT NULL DEFAULT '已報價', created_at TEXT NOT NULL);
        INSERT INTO quotes VALUES (1, 1, 5, '追蹤中', '2026-12-01');
    """)
    old.close()
    row = qt.connect(path).execute("SELECT * FROM quotes").fetchone()
    assert (row["status"], row["discount"], row["lost_reason"]) == ("追蹤中", 5, None)


def test_seed_gives_demo_data_once(db):
    fresh = qt.connect(":memory:")
    qt.seed(fresh)
    qt.seed(fresh)
    s = qt.summary(fresh)
    assert s["counts"] == {"已報價": 1, "追蹤中": 1, "成交": 2, "未成交": 1}
