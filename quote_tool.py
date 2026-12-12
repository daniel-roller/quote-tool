"""客戶需求與報價小工具（Python 標準函式庫 + SQLite；匯出 Excel 需 openpyxl）。

注意：產品資料是虛構範例（見 sample_products.csv），價格不代表任何真實公司。
"""
import csv
import sqlite3
from pathlib import Path

HERE = Path(__file__).parent
DB_PATH = HERE / "quotes.db"
SCHEMA = HERE / "schema.sql"
SAMPLE_CSV = HERE / "sample_products.csv"


class QuoteError(Exception):
    """業務規則錯誤（例如找不到客戶、數量不合理），與程式 bug 區分開。"""


def connect(db_path=DB_PATH):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    return conn


def load_products(conn, csv_path=SAMPLE_CSV):
    """匯入產品表；料號相同就更新，所以可以重複執行。回傳筆數。"""
    with open(csv_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    with conn:
        for r in rows:
            conn.execute(
                "INSERT INTO products VALUES (:sku,:name,:category,:capacity,:ip_level,:unit_price,:lead_days) "
                "ON CONFLICT(sku) DO UPDATE SET name=excluded.name, category=excluded.category, "
                "capacity=excluded.capacity, ip_level=excluded.ip_level, "
                "unit_price=excluded.unit_price, lead_days=excluded.lead_days", r)
    return len(rows)


def add_customer(conn, name, contact=None):
    if not name.strip():
        raise QuoteError("客戶名稱不能空白")
    with conn:
        cur = conn.execute("INSERT INTO customers(name, contact) VALUES (?,?)", (name.strip(), contact))
    return cur.lastrowid


def _customer_exists(conn, customer_id):
    if conn.execute("SELECT 1 FROM customers WHERE id=?", (customer_id,)).fetchone() is None:
        raise QuoteError(f"找不到客戶 #{customer_id}")


def add_requirement(conn, customer_id, category, quantity, min_capacity=0,
                    min_ip_level=0, max_unit_price=None, note=None):
    _customer_exists(conn, customer_id)
    if quantity <= 0:
        raise QuoteError("數量必須大於 0")
    with conn:
        cur = conn.execute(
            "INSERT INTO requirements(customer_id, category, min_capacity, min_ip_level, "
            "quantity, max_unit_price, note) VALUES (?,?,?,?,?,?,?)",
            (customer_id, category, min_capacity, min_ip_level, quantity, max_unit_price, note))
    return cur.lastrowid


# ---------- 依需求挑選產品 ----------

TAX_RATE = 0.05  # 台灣營業稅 5%（報價單另列，方便客戶核對）


def get_requirement(conn, requirement_id):
    row = conn.execute("SELECT * FROM requirements WHERE id=?", (requirement_id,)).fetchone()
    if row is None:
        raise QuoteError(f"找不到需求 #{requirement_id}")
    return row


def match_products(conn, requirement_id):
    """回傳符合需求的產品，由便宜到貴排序。

    條件：類別相同、規格不低於需求、防護等級不低於需求、單價不超過預算（有填才檢查）。
    """
    req = get_requirement(conn, requirement_id)
    sql = ("SELECT * FROM products WHERE category=? AND capacity>=? AND ip_level>=?")
    params = [req["category"], req["min_capacity"], req["min_ip_level"]]
    if req["max_unit_price"] is not None:
        sql += " AND unit_price<=?"
        params.append(req["max_unit_price"])
    sql += " ORDER BY unit_price, sku"
    return conn.execute(sql, params).fetchall()


# ---------- 報價單 ----------

def calc_totals(items, discount_pct=0):
    """items：含 quantity、unit_price 的列。回傳 (小計, 折扣額, 稅額, 總計)，全部四捨五入到整數元。"""
    subtotal = sum(i["quantity"] * i["unit_price"] for i in items)
    discount = round(subtotal * discount_pct / 100)
    tax = round((subtotal - discount) * TAX_RATE)
    return subtotal, discount, tax, subtotal - discount + tax


def create_quote(conn, requirement_id, sku, discount_pct=0):
    """依需求建立報價單：從符合需求的產品中選一項，數量取自需求。

    一張報價單對應一個需求、一個推薦方案；想比較方案，先用 match_products 看清單。
    """
    req = get_requirement(conn, requirement_id)
    allowed = {p["sku"]: p for p in match_products(conn, requirement_id)}
    if sku not in allowed:
        raise QuoteError(f"{sku} 不符合需求 #{requirement_id}，不能報價")
    if not 0 <= discount_pct <= 100:
        raise QuoteError("折扣必須介於 0 到 100")
    with conn:
        cur = conn.execute(
            "INSERT INTO quotes(customer_id, requirement_id, discount_pct) VALUES (?,?,?)",
            (req["customer_id"], requirement_id, discount_pct))
        qid = cur.lastrowid
        conn.execute("INSERT INTO quote_items VALUES (?,?,?,?)",
                     (qid, sku, req["quantity"], allowed[sku]["unit_price"]))
    return qid


def get_quote(conn, quote_id):
    """回傳 (報價單主檔, 明細列表, 金額 tuple)。"""
    q = conn.execute(
        "SELECT q.*, c.name AS customer_name FROM quotes q JOIN customers c ON c.id=q.customer_id "
        "WHERE q.id=?", (quote_id,)).fetchone()
    if q is None:
        raise QuoteError(f"找不到報價單 #{quote_id}")
    items = conn.execute(
        "SELECT i.*, p.name, p.lead_days FROM quote_items i JOIN products p ON p.sku=i.sku "
        "WHERE i.quote_id=? ORDER BY i.unit_price, i.sku", (quote_id,)).fetchall()
    return q, items, calc_totals(items, q["discount_pct"])
