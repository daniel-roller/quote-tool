"""網頁畫面。執行：streamlit run app.py"""
from datetime import date, timedelta

import streamlit as st

import quote as qt

st.set_page_config(page_title="客戶需求與報價工具")
db = qt.connect()
qt.seed(db)

st.title("客戶需求與報價工具")
page = st.sidebar.radio("步驟", ["1 記錄需求", "2 篩選產品與報價", "3 報價單與跟進", "4 庫存", "5 業績總覽"])
if "msg" in st.session_state:
    st.success(st.session_state.pop("msg"))


def done(message):
    st.session_state["msg"] = message
    st.rerun()


if page == "1 記錄需求":
    with st.form("need"):
        customer = st.text_input("客戶名稱（請用虛構名稱）")
        category = st.selectbox("需要的類別", qt.categories(db))
        keywords = st.text_input("規格關鍵字（空格分開，例如：i5 16GB）")
        budget = st.number_input("總預算（含稅）", min_value=1, value=100000, step=1000)
        quantity = st.number_input("數量", min_value=1, step=1)
        if st.form_submit_button("儲存需求"):
            try:
                qt.add_need(db, customer, category, keywords, int(budget), int(quantity))
                done("需求已儲存，接著到第 2 步")
            except ValueError as e:
                st.error(str(e))
    st.dataframe([{"客戶": n["customer"], "類別": n["category"], "規格": n["keywords"],
                   "預算": n["budget"], "數量": n["quantity"], "日期": n["created_at"]}
                  for n in qt.list_needs(db)], hide_index=True, width="stretch")

elif page == "2 篩選產品與報價":
    needs = {n["id"]: n for n in qt.list_needs(db)}
    if not needs:
        st.info("請先到第 1 步記錄需求")
        st.stop()
    need_id = st.selectbox("選擇需求", list(needs), format_func=lambda i:
                           f"{needs[i]['customer']}｜{needs[i]['category']} x{needs[i]['quantity']}")
    need = needs[need_id]
    matches = {p["id"]: p for p in qt.match_products(db, need_id)}
    if not matches:
        st.warning("沒有符合規格和預算的產品，請和客戶確認是否調整需求")
        st.stop()
    st.dataframe([{"料號": p["sku"], "品名": p["name"], "規格": p["spec"], "單價": p["price"]}
                  for p in matches.values()], hide_index=True, width="stretch")
    everything = {p["id"]: p for p in qt.stock_list(db)}
    if st.checkbox("也加購其他類別的產品"):
        options = list(everything)
    else:
        options = list(matches)
    chosen = st.multiselect("報價品項（可多選）", options, format_func=lambda i:
                            f"{everything[i]['name']}（庫存 {everything[i]['qty']}）")
    items = []
    for i in chosen:
        default = need["quantity"] if i in matches else 1
        qty = st.number_input(f"{everything[i]['name']} 數量", min_value=1, value=default, key=f"qty{need_id}_{i}")
        items.append((i, int(qty)))
    if not items:
        st.stop()
    discount = st.slider("整張折扣 %", 0, qt.MAX_DISCOUNT, 0)
    t = qt.totals([(everything[i]["price"], everything[i]["cost"], n) for i, n in items], discount)
    st.metric("含稅總額", f"${t['total']:,}")
    st.caption(f"內部資訊：毛利 ${t['profit']:,}")
    if t["total"] > need["budget"]:
        st.warning(f"超過客戶預算 ${t['total'] - need['budget']:,}")
    if t["profit"] < 0:
        st.error("這個折扣會賠錢")
    if st.button("產生報價單"):
        qid = qt.create_quote(db, need_id, items, discount)
        done(f"已產生報價單 Q{qid:04d}，到第 3 步下載")

elif page == "4 庫存":
    products = {p["id"]: p for p in qt.stock_list(db)}
    for p in products.values():
        if p["qty"] < p["safety_stock"]:
            st.warning(f"低庫存：{p['name']} 剩 {p['qty']}")
    st.dataframe([{"料號": p["sku"], "品名": p["name"], "庫存": p["qty"], "安全庫存": p["safety_stock"]}
                  for p in products.values()], hide_index=True, width="stretch")
    with st.form("restock"):
        pid = st.selectbox("進貨產品", list(products), format_func=lambda i: products[i]["name"])
        qty = st.number_input("進貨數量", min_value=1, step=1)
        if st.form_submit_button("入庫"):
            qt.stock_in(db, pid, int(qty))
            done("已入庫")

elif page == "5 業績總覽":
    s = qt.summary(db)
    a, b, c = st.columns(3)
    a.metric("成交率", "尚無資料" if s["win_rate"] is None else f"{s['win_rate']:.0%}")
    b.metric("成交金額（未稅）", f"${s['revenue']:,}")
    c.metric("毛利", f"${s['profit']:,}")
    st.caption("成交率 = 成交 ÷（成交＋未成交），還在進行中的報價不列入。")
    st.subheader("報價狀態")
    st.bar_chart([{"狀態": k, "張數": v} for k, v in s["counts"].items()],
                 x="狀態", y="張數", horizontal=True, sort=False)
    st.subheader("未成交原因")
    if s["counts"]["未成交"]:
        st.dataframe([{"原因": k, "張數": v} for k, v in s["lost_reasons"].items() if v],
                     hide_index=True, width="stretch")
    else:
        st.info("目前沒有未成交的報價")

else:
    for d in qt.due_followups(db, date.today().isoformat()):
        st.warning(f"該跟進了：Q{d['quote_id']:04d} {d['customer']}（{d['next_date']}）{d['note']}")
    quotes = {q["id"]: q for q in qt.list_quotes(db)}
    if not quotes:
        st.info("還沒有報價單")
        st.stop()
    # 選單文字不放狀態：文字一變，Streamlit 會跳回第一張報價單
    qid = st.selectbox("選擇報價單", list(quotes), format_func=lambda i: f"Q{i:04d} {quotes[i]['customer']}")
    q = quotes[qid]
    st.dataframe([{"品名": i["name"], "單價": i["price"], "數量": i["qty"]} for i in q["items"]],
                 hide_index=True, width="stretch")
    st.write(f"折扣 {q['discount']}%｜未稅 ${q['subtotal']:,}｜稅 ${q['tax']:,}｜**含稅 ${q['total']:,}**")
    st.caption(f"狀態 {q['status']}｜報價日期 {q['created_at']}｜有效期限 {qt.valid_until(q)}")
    left, right = st.columns(2)
    left.download_button("下載給客戶的報價單 (Excel)", qt.customer_xlsx(q), f"Q{qid:04d}.xlsx",
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
    right.download_button("下載 CSV", qt.customer_csv(q).encode("utf-8-sig"), f"Q{qid:04d}.csv", "text/csv")
    if q["status"] in ("成交", "未成交"):
        reason = f"（原因：{q['lost_reason']}）" if q["lost_reason"] else ""
        st.info(f"這張報價已結案：{q['status']}{reason}")
        st.stop()
    if st.button("客戶下單：成交並出庫"):
        try:
            qt.ship(db, qid)
            done("已成交，庫存已扣除")
        except ValueError as e:
            st.error(str(e))
    # 狀態放在表單外面，選了「未成交」才能馬上換成原因欄位
    status = st.selectbox("跟進後的狀態", qt.FOLLOWUP_STATUSES, key=f"status{qid}")
    with st.form("follow", clear_on_submit=True):
        note = st.text_input("這次聯絡的內容")
        next_date = reason = None
        if status == "未成交":
            reason = st.selectbox("未成交原因（必選）", qt.LOST_REASONS, index=None, placeholder="請選擇")
        else:
            next_date = st.date_input("下次跟進日", date.today() + timedelta(days=7)).isoformat()
        if st.form_submit_button("新增跟進紀錄"):
            try:
                qt.add_followup(db, qid, note, status, next_date, reason)
                done("已記錄")
            except ValueError as e:
                st.error(str(e))
    for f in qt.followups(db, qid):
        st.write(f"- {f['created_at']}｜{f['note']}" + (f"｜下次 {f['next_date']}" if f["next_date"] else ""))
