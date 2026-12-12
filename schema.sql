-- 客戶需求與報價小工具：資料表設計（SQLite）
-- 產品資料為虛構範例，與任何真實公司、價格無關。

CREATE TABLE IF NOT EXISTS customers (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    contact    TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- 產品表：capacity = 主要規格數值（例如每分鐘處理量），ip_level = 防塵防水等級（0~9，越大越耐用）
CREATE TABLE IF NOT EXISTS products (
    sku        TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    category   TEXT NOT NULL,
    capacity   INTEGER NOT NULL CHECK (capacity >= 0),
    ip_level   INTEGER NOT NULL CHECK (ip_level BETWEEN 0 AND 9),
    unit_price INTEGER NOT NULL CHECK (unit_price >= 0),
    lead_days  INTEGER NOT NULL DEFAULT 0
);

-- 客戶需求：想要哪一類產品、最低規格、數量、單價預算上限（可不填）
CREATE TABLE IF NOT EXISTS requirements (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id    INTEGER NOT NULL REFERENCES customers(id),
    category       TEXT NOT NULL,
    min_capacity   INTEGER NOT NULL DEFAULT 0,
    min_ip_level   INTEGER NOT NULL DEFAULT 0,
    quantity       INTEGER NOT NULL CHECK (quantity > 0),
    max_unit_price INTEGER,
    note           TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS quotes (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id    INTEGER NOT NULL REFERENCES customers(id),
    requirement_id INTEGER REFERENCES requirements(id),
    discount_pct   REAL NOT NULL DEFAULT 0 CHECK (discount_pct BETWEEN 0 AND 100),
    created_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- 報價明細：單價是「報價當下」的快照，之後產品調價不會改到舊報價單
CREATE TABLE IF NOT EXISTS quote_items (
    quote_id   INTEGER NOT NULL REFERENCES quotes(id),
    sku        TEXT NOT NULL REFERENCES products(sku),
    quantity   INTEGER NOT NULL CHECK (quantity > 0),
    unit_price INTEGER NOT NULL,
    PRIMARY KEY (quote_id, sku)
);

CREATE TABLE IF NOT EXISTS followups (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id      INTEGER NOT NULL REFERENCES customers(id),
    quote_id         INTEGER REFERENCES quotes(id),
    note             TEXT NOT NULL,
    next_action_date TEXT,
    created_at       TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
