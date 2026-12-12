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


# ---------- 匯出 Excel ----------

def export_quote_xlsx(conn, quote_id, out_path=None):
    """把報價單匯出成 .xlsx（金額用公式，客戶打開可自行核對）。回傳檔案路徑。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    q, items, (subtotal, discount, tax, total) = get_quote(conn, quote_id)
    out_path = Path(out_path or HERE / f"quote_{quote_id}.xlsx")

    wb = Workbook()
    ws = wb.active
    ws.title = "報價單"
    ws["A1"] = f"報價單 #{quote_id}（範例，非正式文件）"
    ws["A1"].font = Font(size=14, bold=True)
    ws["A2"] = "客戶"
    ws["B2"] = q["customer_name"]
    ws["A3"] = "報價日期"
    ws["B3"] = q["created_at"][:10]

    header = ["料號", "品名", "數量", "單價", "小計", "交期（天）"]
    for col, text in enumerate(header, 1):
        c = ws.cell(row=5, column=col, value=text)
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
    row = 6
    for it in items:
        ws.append([it["sku"], it["name"], it["quantity"], it["unit_price"],
                   f"=C{row}*D{row}", it["lead_days"]])
        row += 1
    last = row - 1
    sum_rows = [
        ("小計", f"=SUM(E6:E{last})"),
        (f"折扣 {q['discount_pct']:g}%", f"=-ROUND(E{last + 2}*{q['discount_pct']}/100,0)"),
        ("營業稅 5%", f"=ROUND((E{last + 2}+E{last + 3})*{TAX_RATE},0)"),
        ("總計", f"=E{last + 2}+E{last + 3}+E{last + 4}"),
    ]
    for i, (label, formula) in enumerate(sum_rows):
        ws.cell(row=last + 2 + i, column=4, value=label).font = Font(bold=(label == "總計"))
        c = ws.cell(row=last + 2 + i, column=5, value=formula)
        c.font = Font(bold=(label == "總計"))
    ws.cell(row=last + 7, column=1, value="※ 產品與價格皆為虛構範例資料。").alignment = Alignment(wrap_text=False)

    for col, width in zip("ABCDEF", (14, 34, 8, 12, 14, 12)):
        ws.column_dimensions[col].width = width
    for r in range(6, last + 6):
        for col in "DE":
            ws[f"{col}{r}"].number_format = "#,##0"
    wb.save(out_path)
    return out_path


# ---------- 跟進紀錄 ----------

def add_followup(conn, customer_id, note, quote_id=None, next_action_date=None):
    _customer_exists(conn, customer_id)
    if not note.strip():
        raise QuoteError("跟進內容不能空白")
    with conn:
        cur = conn.execute(
            "INSERT INTO followups(customer_id, quote_id, note, next_action_date) VALUES (?,?,?,?)",
            (customer_id, quote_id, note.strip(), next_action_date))
    return cur.lastrowid


def list_followups(conn, customer_id=None, due_by=None):
    """列出跟進紀錄；due_by='2026-12-20' 會只列出「下次行動日」在該日(含)以前的，用來查該跟誰聯絡了。"""
    sql = ("SELECT f.*, c.name AS customer_name FROM followups f "
           "JOIN customers c ON c.id=f.customer_id WHERE 1=1")
    params = []
    if customer_id is not None:
        sql += " AND f.customer_id=?"
        params.append(customer_id)
    if due_by is not None:
        sql += " AND f.next_action_date IS NOT NULL AND f.next_action_date<=?"
        params.append(due_by)
    sql += " ORDER BY f.next_action_date IS NULL, f.next_action_date, f.id"
    return conn.execute(sql, params).fetchall()


# ---------- 指令列介面 ----------

def _print_products(rows):
    if not rows:
        print("沒有符合條件的產品（可以放寬規格或預算再試）。")
    for p in rows:
        print(f"  {p['sku']:<12} {p['name']}  規格{p['capacity']} 防護{p['ip_level']} "
              f"單價 {p['unit_price']:,} 交期{p['lead_days']}天")


def demo(conn):
    load_products(conn)
    cid = add_customer(conn, "範例客戶：小明五金行（虛構）", "0900-000-000")
    rid = add_requirement(conn, cid, "掃描器", quantity=4, min_capacity=100,
                          min_ip_level=5, max_unit_price=15000, note="倉庫出貨用，環境多灰塵")
    print(f"已建立示範客戶 #{cid}、需求 #{rid}。接著試試：")
    print(f"  python quote_tool.py match {rid}")
    print(f"  python quote_tool.py quote {rid} DEMO-SC-200 -d 5")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="客戶需求與報價小工具（範例資料皆為虛構）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="載入範例產品並建立示範客戶與需求")
    sub.add_parser("products", help="列出所有產品")
    p = sub.add_parser("customer", help="新增客戶"); p.add_argument("name"); p.add_argument("-c", "--contact")
    sub.add_parser("customers", help="列出客戶")
    p = sub.add_parser("need", help="記錄客戶需求")
    p.add_argument("customer_id", type=int); p.add_argument("category"); p.add_argument("quantity", type=int)
    p.add_argument("--min-capacity", type=int, default=0); p.add_argument("--min-ip", type=int, default=0)
    p.add_argument("--max-price", type=int); p.add_argument("-n", "--note")
    p = sub.add_parser("match", help="依需求挑選產品"); p.add_argument("requirement_id", type=int)
    p = sub.add_parser("quote", help="建立報價單")
    p.add_argument("requirement_id", type=int); p.add_argument("sku"); p.add_argument("-d", "--discount", type=float, default=0)
    p = sub.add_parser("show", help="顯示報價單"); p.add_argument("quote_id", type=int)
    p = sub.add_parser("export", help="匯出報價單 Excel"); p.add_argument("quote_id", type=int); p.add_argument("-o", "--out")
    p = sub.add_parser("follow", help="新增跟進紀錄")
    p.add_argument("customer_id", type=int); p.add_argument("note")
    p.add_argument("-q", "--quote", type=int); p.add_argument("--next", help="下次行動日 YYYY-MM-DD")
    p = sub.add_parser("followups", help="列出跟進紀錄")
    p.add_argument("-c", "--customer", type=int); p.add_argument("--due-by", help="只看此日(含)以前該行動的")
    args = ap.parse_args(argv)

    conn = connect()
    try:
        if args.cmd == "demo":
            demo(conn)
        elif args.cmd == "products":
            _print_products(conn.execute("SELECT * FROM products ORDER BY category, unit_price").fetchall())
        elif args.cmd == "customer":
            print(f"已新增客戶 #{add_customer(conn, args.name, args.contact)}")
        elif args.cmd == "customers":
            for c in conn.execute("SELECT * FROM customers ORDER BY id"):
                print(f"  #{c['id']} {c['name']} {c['contact'] or ''}")
        elif args.cmd == "need":
            rid = add_requirement(conn, args.customer_id, args.category, args.quantity,
                                  args.min_capacity, args.min_ip, args.max_price, args.note)
            print(f"已記錄需求 #{rid}")
        elif args.cmd == "match":
            _print_products(match_products(conn, args.requirement_id))
        elif args.cmd == "quote":
            qid = create_quote(conn, args.requirement_id, args.sku, args.discount)
            print(f"已建立報價單 #{qid}")
            _show_quote(conn, qid)
        elif args.cmd == "show":
            _show_quote(conn, args.quote_id)
        elif args.cmd == "export":
            print(f"已匯出：{export_quote_xlsx(conn, args.quote_id, args.out)}")
        elif args.cmd == "follow":
            print(f"已新增跟進 #{add_followup(conn, args.customer_id, args.note, args.quote, args.next)}")
        elif args.cmd == "followups":
            for f in list_followups(conn, args.customer, args.due_by):
                print(f"  [{f['next_action_date'] or '未定'}] {f['customer_name']}：{f['note']}")
    except QuoteError as e:
        print(f"錯誤：{e}")
        return 1
    return 0


def _show_quote(conn, quote_id):
    q, items, (subtotal, discount, tax, total) = get_quote(conn, quote_id)
    print(f"報價單 #{quote_id}  客戶：{q['customer_name']}")
    for it in items:
        print(f"  {it['sku']} {it['name']} x{it['quantity']} @ {it['unit_price']:,}")
    print(f"  小計 {subtotal:,}  折扣 -{discount:,}  營業稅 {tax:,}  總計 {total:,}")


if __name__ == "__main__":
    raise SystemExit(main())
