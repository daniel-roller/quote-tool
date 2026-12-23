"""客戶需求與報價的核心邏輯。金額一律用整數（新台幣元）。"""
import sqlite3
from datetime import date

TAX_RATE = 5  # 營業稅 %
MAX_DISCOUNT = 30  # 折扣上限 %
FOLLOWUP_STATUSES = ["追蹤中", "未成交"]  # 「成交」只能透過 ship()，才會扣庫存

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY, sku TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
    category TEXT NOT NULL, spec TEXT NOT NULL,
    price INTEGER NOT NULL CHECK (price > 0), cost INTEGER NOT NULL CHECK (cost > 0),
    safety_stock INTEGER NOT NULL DEFAULT 0
);
-- 庫存和報價共用同一張產品表；庫存量由進出紀錄加總
CREATE TABLE IF NOT EXISTS movements (
    id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products(id),
    change INTEGER NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS needs (
    id INTEGER PRIMARY KEY, customer TEXT NOT NULL, category TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT '', budget INTEGER NOT NULL, quantity INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY, need_id INTEGER NOT NULL REFERENCES needs(id),
    discount INTEGER NOT NULL, status TEXT NOT NULL DEFAULT '已報價', created_at TEXT NOT NULL
);
-- 明細存「報價當時」的品名和價格，之後改產品價格，舊報價不會跟著變
CREATE TABLE IF NOT EXISTS quote_items (
    id INTEGER PRIMARY KEY, quote_id INTEGER NOT NULL REFERENCES quotes(id),
    sku TEXT NOT NULL, name TEXT NOT NULL,
    price INTEGER NOT NULL, cost INTEGER NOT NULL, qty INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS followups (
    id INTEGER PRIMARY KEY, quote_id INTEGER NOT NULL REFERENCES quotes(id),
    note TEXT NOT NULL, next_date TEXT, created_at TEXT NOT NULL
);
"""


def connect(path="quote.db"):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    return db


def _rows(cursor):
    return [dict(r) for r in cursor]


def add_product(db, sku, name, category, spec, price, cost):
    with db:  # with 區塊：成功就存檔，出錯就復原
        return db.execute(
            "INSERT INTO products (sku, name, category, spec, price, cost) VALUES (?,?,?,?,?,?)",
            (sku, name, category, spec, price, cost)).lastrowid


def set_price(db, product_id, price):
    with db:
        db.execute("UPDATE products SET price = ? WHERE id = ?", (price, product_id))


def add_need(db, customer, category, keywords, budget, quantity):
    if not customer.strip():
        raise ValueError("客戶名稱不能空白")
    if budget <= 0 or quantity <= 0:
        raise ValueError("預算和數量必須大於 0")
    with db:
        return db.execute(
            "INSERT INTO needs (customer, category, keywords, budget, quantity, created_at) VALUES (?,?,?,?,?,?)",
            (customer.strip(), category, keywords.strip(), budget, quantity,
             date.today().isoformat())).lastrowid


def list_needs(db):
    return _rows(db.execute("SELECT * FROM needs ORDER BY id DESC"))


def categories(db):
    return [r[0] for r in db.execute("SELECT DISTINCT category FROM products ORDER BY category")]


def match_products(db, need_id):
    """同類別、含所有規格關鍵字、含稅總價不超過預算，便宜的排前面。"""
    need = db.execute("SELECT * FROM needs WHERE id = ?", (need_id,)).fetchone()
    words = need["keywords"].lower().split()
    found = []
    for p in _rows(db.execute("SELECT * FROM products WHERE category = ? ORDER BY price",
                              (need["category"],))):
        text = f"{p['name']} {p['spec']}".lower()
        total = totals([(p["price"], p["cost"], need["quantity"])], 0)["total"]
        if all(w in text for w in words) and total <= need["budget"]:
            found.append(p)
    return found


def totals(lines, discount):
    """lines 是 (單價, 成本, 數量) 的清單。回傳未稅、稅金、含稅總額、毛利。"""
    if not 0 <= discount <= MAX_DISCOUNT:
        raise ValueError(f"折扣必須在 0 到 {MAX_DISCOUNT}% 之間")
    gross = sum(price * qty for price, _, qty in lines)
    subtotal = (gross * (100 - discount) + 50) // 100  # 四捨五入到元
    tax = (subtotal * TAX_RATE + 50) // 100
    profit = subtotal - sum(cost * qty for _, cost, qty in lines)
    return {"subtotal": subtotal, "tax": tax, "total": subtotal + tax, "profit": profit}


def create_quote(db, need_id, items, discount=0):
    """items 是 [(產品 id, 數量), ...]。全部成功才存檔。"""
    if not items:
        raise ValueError("至少要選一項產品")
    totals([], discount)  # 先檢查折扣
    with db:
        quote_id = db.execute(
            "INSERT INTO quotes (need_id, discount, created_at) VALUES (?,?,?)",
            (need_id, discount, date.today().isoformat())).lastrowid
        for product_id, qty in items:
            p = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if p is None or qty <= 0:
                raise ValueError("產品不存在或數量不正確")
            db.execute(
                "INSERT INTO quote_items (quote_id, sku, name, price, cost, qty) VALUES (?,?,?,?,?,?)",
                (quote_id, p["sku"], p["name"], p["price"], p["cost"], qty))
    return quote_id


def get_quote(db, quote_id):
    q = dict(db.execute(
        "SELECT q.*, n.customer FROM quotes q JOIN needs n ON n.id = q.need_id WHERE q.id = ?",
        (quote_id,)).fetchone())
    q["items"] = _rows(db.execute("SELECT * FROM quote_items WHERE quote_id = ?", (quote_id,)))
    q.update(totals([(i["price"], i["cost"], i["qty"]) for i in q["items"]], q["discount"]))
    return q


def list_quotes(db):
    return [get_quote(db, r[0]) for r in db.execute("SELECT id FROM quotes ORDER BY id DESC").fetchall()]


def customer_csv(quote):
    """給客戶的報價單：刻意不放成本和毛利。"""
    lines = [f"報價單 Q{quote['id']:04d},客戶,{_cell(quote['customer'])}",
             f"日期,{quote['created_at']}", "", "料號,品名,單價,數量,金額"]
    for i in quote["items"]:
        lines.append(f"{_cell(i['sku'])},{_cell(i['name'])},{i['price']},{i['qty']},{i['price'] * i['qty']}")
    lines += ["", f"折扣,{quote['discount']}%", f"未稅金額,{quote['subtotal']}",
              f"營業稅,{quote['tax']}", f"含稅總額,{quote['total']}"]
    return "\n".join(lines)


def _cell(text):
    # 避免逗號弄亂欄位，也避免 Excel 把 = 開頭的文字當公式執行
    if text.startswith(("=", "+", "-", "@")):
        text = "'" + text
    return '"' + text.replace('"', '""') + '"'


def add_followup(db, quote_id, note, status, next_date=None):
    if not note.strip():
        raise ValueError("跟進內容不能空白")
    if status not in FOLLOWUP_STATUSES:
        raise ValueError("狀態不正確")
    if get_quote(db, quote_id)["status"] == "成交":
        raise ValueError("這張報價已經成交出庫")
    with db:
        db.execute("INSERT INTO followups (quote_id, note, next_date, created_at) VALUES (?,?,?,?)",
                   (quote_id, note.strip(), next_date, date.today().isoformat()))
        db.execute("UPDATE quotes SET status = ? WHERE id = ?", (status, quote_id))


def followups(db, quote_id):
    return _rows(db.execute("SELECT * FROM followups WHERE quote_id = ? ORDER BY id DESC", (quote_id,)))


def due_followups(db, today):
    """每張未結案報價只看最新一次跟進，約定日到了就列出。"""
    return _rows(db.execute("""
        SELECT q.id AS quote_id, n.customer, f.next_date, f.note
        FROM followups f
        JOIN quotes q ON q.id = f.quote_id
        JOIN needs n ON n.id = q.need_id
        WHERE f.id = (SELECT MAX(id) FROM followups WHERE quote_id = q.id)
          AND q.status NOT IN ('成交', '未成交')
          AND f.next_date <= ?
        ORDER BY f.next_date
    """, (today,)))


def stock(db, product_id):
    return db.execute("SELECT COALESCE(SUM(change), 0) FROM movements WHERE product_id = ?",
                      (product_id,)).fetchone()[0]


def stock_in(db, product_id, qty, reason="進貨"):
    if qty <= 0:
        raise ValueError("數量必須大於 0")
    with db:
        db.execute("INSERT INTO movements (product_id, change, reason, created_at) VALUES (?,?,?,?)",
                   (product_id, qty, reason, date.today().isoformat()))


def stock_list(db):
    return [{**p, "qty": stock(db, p["id"])}
            for p in _rows(db.execute("SELECT * FROM products ORDER BY sku"))]


def ship(db, quote_id):
    """成交出庫：所有品項都夠才扣庫存並改成「成交」，任何一項不足就全部不動。"""
    with db:
        db.execute("BEGIN IMMEDIATE")  # 先鎖住，避免同一張單被出兩次
        quote = get_quote(db, quote_id)
        if quote["status"] in ("成交", "未成交"):
            raise ValueError("這張報價已經結案")
        for item in quote["items"]:
            product_id = db.execute("SELECT id FROM products WHERE sku = ?", (item["sku"],)).fetchone()[0]
            have = stock(db, product_id)
            if have < item["qty"]:
                raise ValueError(f"{item['name']} 庫存不足：需要 {item['qty']}，只有 {have}")
            db.execute("INSERT INTO movements (product_id, change, reason, created_at) VALUES (?,?,?,?)",
                       (product_id, -item["qty"], f"報價單 Q{quote_id:04d} 出貨", date.today().isoformat()))
        db.execute("UPDATE quotes SET status = '成交' WHERE id = ?", (quote_id,))


def seed(db):
    """虛構範例資料。"""
    if db.execute("SELECT 1 FROM products").fetchone():
        return
    for row in [
        ("NB-A14", "商用筆電 A14", "筆電", "14吋 i5 16GB 512GB", 28900, 24500),
        ("NB-B15", "商用筆電 B15", "筆電", "15吋 i7 16GB 1TB", 38900, 33000),
        ("NB-C13", "輕薄筆電 C13", "筆電", "13吋 i5 8GB 256GB", 23900, 20800),
        ("SW-08", "8 埠交換器", "網路設備", "8埠 Gigabit", 1500, 1100),
        ("SW-24P", "24 埠 PoE 交換器", "網路設備", "24埠 Gigabit PoE 網管", 12800, 10200),
        ("AP-AX", "Wi-Fi 6 基地台", "網路設備", "WiFi6 PoE", 4200, 3200),
        ("SV-T1", "入門直立伺服器", "伺服器", "Xeon 16GB 2TB", 42000, 35500),
        ("SV-R1", "1U 機架伺服器", "伺服器", "Xeon 32GB 4TB RAID", 78000, 66000),
    ]:
        product_id = add_product(db, *row)
        stock_in(db, product_id, 10, "期初庫存（虛構資料）")
        with db:
            db.execute("UPDATE products SET safety_stock = 3 WHERE id = ?", (product_id,))
