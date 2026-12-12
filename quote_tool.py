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
