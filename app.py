"""網頁畫面。執行：streamlit run app.py"""
from datetime import date, timedelta

import streamlit as st

import quote as qt

st.set_page_config(page_title="客戶需求與報價工具")
db = qt.connect()
qt.seed(db)

st.title("客戶需求與報價工具")
page = st.sidebar.radio("步驟", ["1 記錄需求", "2 篩選產品與報價", "3 報價單與跟進"])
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
    pid = st.selectbox("選一項報價", list(matches), format_func=lambda i: matches[i]["name"])
    discount = st.slider("折扣 %", 0, qt.MAX_DISCOUNT, 0)
    p = matches[pid]
    t = qt.totals([(p["price"], p["cost"], need["quantity"])], discount)
    st.metric("含稅總額", f"${t['total']:,}")
    st.caption(f"內部資訊：毛利 ${t['profit']:,}")
    if t["profit"] < 0:
        st.error("這個折扣會賠錢")
    if st.button("產生報價單"):
        qid = qt.create_quote(db, need_id, [(pid, need["quantity"])], discount)
        done(f"已產生報價單 Q{qid:04d}，到第 3 步下載")

else:
    for d in qt.due_followups(db, date.today().isoformat()):
        st.warning(f"該跟進了：Q{d['quote_id']:04d} {d['customer']}（{d['next_date']}）{d['note']}")
    quotes = {q["id"]: q for q in qt.list_quotes(db)}
    if not quotes:
        st.info("還沒有報價單")
        st.stop()
    qid = st.selectbox("選擇報價單", list(quotes), format_func=lambda i:
                       f"Q{i:04d} {quotes[i]['customer']}（{quotes[i]['status']}）")
    q = quotes[qid]
    st.dataframe([{"品名": i["name"], "單價": i["price"], "數量": i["qty"]} for i in q["items"]],
                 hide_index=True, width="stretch")
    st.write(f"折扣 {q['discount']}%｜未稅 ${q['subtotal']:,}｜稅 ${q['tax']:,}｜**含稅 ${q['total']:,}**")
    st.download_button("下載給客戶的報價單 (CSV)", qt.customer_csv(q).encode("utf-8-sig"),
                       f"Q{qid:04d}.csv", "text/csv")
    with st.form("follow", clear_on_submit=True):
        note = st.text_input("這次聯絡的內容")
        status = st.selectbox("狀態", qt.STATUSES, index=1)
        next_date = st.date_input("下次跟進日", date.today() + timedelta(days=7))
        if st.form_submit_button("新增跟進紀錄"):
            try:
                qt.add_followup(db, qid, note, status, next_date.isoformat())
                done("已記錄")
            except ValueError as e:
                st.error(str(e))
    for f in qt.followups(db, qid):
        st.write(f"- {f['created_at']}｜{f['note']}｜下次 {f['next_date']}")
