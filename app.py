"""Streamlit приложение: оценка на акция по 5 метода + ред за таблицата "Оценка по 6 метода".

Старт:  pip install -r requirements.txt   и   streamlit run app.py
Данните идват от Yahoo Finance (yfinance), без AI и без токени.
"""
from __future__ import annotations

import datetime as dt
import io

import pandas as pd
import streamlit as st
import yfinance as yf

import valuation as V

SHEET_ID = "1ZvvuSrAfcXNJBB9t0wOqRkTuWgbJYvtWkHp2XLG_mQo"
SHEET_TAB = "Оценка по 6 метода"

st.set_page_config(page_title="Оценка на акции", layout="wide")
st.title("Оценка на акции по 5 метода")
st.caption("Данни: Yahoo Finance. Параметрите вляво са твои допускания, не факти. "
           "Шилър и PEG са груби оценки.")


# ---------------------------------------------------------------- данни
def _num(x):
    try:
        if x is None:
            return None
        x = float(x)
        return None if x != x else x   # NaN -> None
    except Exception:
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def fx_rate(src: str, dst: str) -> float:
    if src == dst:
        return 1.0
    if src == "GBp":
        return fx_rate("GBP", dst) / 100.0
    try:
        h = yf.Ticker(f"{src}{dst}=X").history(period="5d")
        return float(h["Close"].dropna().iloc[-1])
    except Exception:
        h = yf.Ticker(f"{dst}{src}=X").history(period="5d")
        return 1.0 / float(h["Close"].dropna().iloc[-1])


@st.cache_data(ttl=3600, show_spinner=False)
def load(ticker: str) -> dict:
    t = yf.Ticker(ticker)
    info = t.info or {}
    d = {"info": info}

    def row(df, *names):
        for n in names:
            if df is not None and n in df.index:
                return [_num(v) for v in df.loc[n].tolist()]
        return []

    try:
        inc = t.income_stmt
    except Exception:
        inc = None
    try:
        bal = t.balance_sheet
    except Exception:
        bal = None
    try:
        est = t.earnings_estimate
    except Exception:
        est = None

    d["eps_hist"] = [e for e in row(inc, "Diluted EPS", "Basic EPS") if e is not None]
    d["ebit"] = (row(inc, "EBIT", "Operating Income") or [None])[0]
    d["interest"] = (row(inc, "Interest Expense", "Interest Expense Non Operating") or [None])[0]
    d["tax_rate"] = (row(inc, "Tax Rate For Calcs") or [None])[0]
    d["equity"] = (row(bal, "Stockholders Equity", "Common Stock Equity") or [None])[0]
    g_cur = g_next = None
    try:
        g_cur = _num(est.loc["0y", "growth"])
        g_next = _num(est.loc["+1y", "growth"])
    except Exception:
        pass
    d["g_cur"], d["g_next"] = g_cur, g_next
    return d


def build(ticker: str, p_manual: V.Params, auto: bool, use: dict, growth_override):
    d = load(ticker)
    i = d["info"]
    if not i or not (i.get("currentPrice") or i.get("regularMarketPrice")):
        return None

    price_ccy = i.get("currency", "USD")
    fin_ccy = i.get("financialCurrency", price_ccy)
    price = _num(i.get("currentPrice") or i.get("regularMarketPrice"))
    f_fin = fx_rate(fin_ccy, price_ccy) if fin_ccy != price_ccy else 1.0
    to_usd = fx_rate(price_ccy, "USD")

    shares = _num(i.get("sharesOutstanding"))
    ebitda = (_num(i.get("ebitda")) or 0) * f_fin or None
    fcf = (_num(i.get("freeCashflow")) or 0) * f_fin or None
    debt = (_num(i.get("totalDebt")) or 0) * f_fin
    cash = (_num(i.get("totalCash")) or 0) * f_fin
    net_debt = debt - cash
    fwd_eps = _num(i.get("forwardEps"))
    ttm_eps = _num(i.get("trailingEps"))
    financial = i.get("sector") == "Financial Services"

    hist = d["eps_hist"]
    eps_last = V.safe_div(hist[0] - hist[1], abs(hist[1])) if len(hist) >= 2 and hist[1] else None
    g_cur, g_next = d["g_cur"], d["g_next"]
    g_for_peg = growth_override if growth_override is not None else g_next

    # ROIC (груба: EBIT*(1-данък) / (дълг + капитал - кеш))
    roic = None
    if d["ebit"] and d["equity"]:
        tax = d["tax_rate"] if d["tax_rate"] is not None else 0.21
        ic = debt + d["equity"] * f_fin - cash
        roic = V.safe_div(d["ebit"] * f_fin * (1 - tax), ic)
    coverage = V.safe_div(d["ebit"], abs(d["interest"])) if d["ebit"] and d["interest"] else None
    nd_ebitda = V.safe_div(net_debt, ebitda)
    cur_ratio = _num(i.get("currentRatio"))
    beta = _num(i.get("beta"))
    roe = _num(i.get("returnOnEquity"))

    # параметри: автоматично (по сектор, ръст и бета) или ръчно от страничната лента
    if auto:
        gs = [x for x in (g_cur, g_next) if x is not None]
        g_auto = growth_override if growth_override is not None else (sum(gs) / len(gs) if gs else None)
        p = V.auto_params(i.get("sector"), g_auto, beta)
    else:
        p = p_manual

    vals = {}
    if financial:
        bvps = _num(i.get("bookValue"))
        vals["P/B x ROE (вместо EV/EBITDA)"] = V.pb_roe_value(bvps, roe, p.ke, p.pb_per_roe)
        vals["DDM (вместо DCF)"] = V.ddm_value(_num(i.get("dividendRate")), p.ke, p.div_growth)
    else:
        vals["EV/EBITDA"] = V.ev_ebitda_value(ebitda, net_debt, shares, p.ev_ebitda_mult)
        vals["DCF"] = V.dcf_value(fcf, net_debt, shares, p.fcf_growth, p.wacc,
                                  p.terminal_growth, fade=auto)
    vals["Шилър"] = V.shiller_value(hist, p.shiller_mult)
    vals["PEG"] = V.peg_value(fwd_eps, g_for_peg, p.peg_target)
    vals["Forward P/E"] = V.forward_pe_value(fwd_eps, p.fwd_pe_target)

    fair = V.combine(vals, use)
    potential = V.safe_div(fair, price)
    potential = None if potential is None else potential - 1
    tgt = _num(i.get("targetMeanPrice"))
    key = (i.get("recommendationKey") or "none").lower()

    keys = list(vals.keys())
    # подреждане: EV/EBITDA, Шилър, PEG, Forward P/E, DCF
    def g(name_part):
        for k in keys:
            if k.startswith(name_part):
                return vals[k]
        return None

    row_ = {
        "Дата": dt.date.today().isoformat(),
        "Тикер": ticker.upper(),
        "Компания": i.get("longName") or i.get("shortName"),
        "Валута на листинга": price_ccy,
        "Цена (USD)": price * to_usd,
        "EV/EBITDA (USD)": None if g("EV") is None and g("P/B") is None else (g("EV") if g("EV") is not None else g("P/B")),
        "Шилър (USD)": g("Шилър"),
        "PEG (USD)": g("PEG"),
        "Forward P/E (USD)": g("Forward"),
        "DCF (USD)": g("DCF") if g("DCF") is not None else g("DDM"),
        "Средна справедлива (USD)": fair,
        "Потенциал": potential,
        "Заключение": V.verdict(potential),
        "Нетен дълг (млрд USD)": "n/a" if financial else net_debt * to_usd / 1e9,
        "ROIC": "n/a" if financial else roic,
        "Ликвидност (текуща)": "n/a" if financial else cur_ratio,
        "Ръст EPS миналата година": eps_last,
        "Очакван ръст EPS текуща година": g_cur,
        "Очакван ръст EPS следваща година": g_next,
        "Целева цена анализатори (USD)": None if tgt is None else tgt * to_usd,
        "Потенциал по анализатори": V.safe_div(tgt, price) - 1 if tgt and price else None,
        "Препоръка анализатори": V.REC_MAP.get(key, key),
        "Ниво на риск": V.risk_rating(nd_ebitda, coverage, cur_ratio, beta, roic, financial),
    }
    # валутите на методите -> USD
    for c in ["EV/EBITDA (USD)", "Шилър (USD)", "PEG (USD)", "Forward P/E (USD)",
              "DCF (USD)", "Средна справедлива (USD)"]:
        if row_[c] is not None:
            row_[c] = row_[c] * to_usd
    for c in ["EV/EBITDA (USD)", "Шилър (USD)", "PEG (USD)", "Forward P/E (USD)", "DCF (USD)"]:
        if row_[c] is None:
            row_[c] = "n/a"
    # EPS изцяло в валутата на отчитане, затова не се конвертира; растежът е в %
    extra = {
        "financial": financial, "price_ccy": price_ccy, "fin_ccy": fin_ccy,
        "ttm_eps": ttm_eps, "fwd_eps": fwd_eps, "nd_ebitda": nd_ebitda,
        "coverage": coverage, "beta": beta, "to_usd": to_usd, "vals": vals,
        "fx_note": f"1 {price_ccy} = {to_usd:.4f} USD",
        "params": p, "sector": i.get("sector"),
    }
    return row_, extra


# ---------------------------------------------------------------- интерфейс
with st.sidebar:
    st.header("Допускания")
    auto = st.checkbox(
        "Автоматични параметри (препоръчително)", True,
        help="Мултипликатори, WACC и начален ръст се изчисляват от сектора, очаквания ръст на "
             "EPS и бетата на всяка компания. Изключи го, за да задаваш всичко ръчно.",
    )
    st.caption("Ръчните полета по-долу се ползват само при изключен автоматичен режим.")
    p = V.Params(
        ev_ebitda_mult=st.number_input("Справедлив EV/EBITDA", 1.0, 40.0, 10.0, 0.5),
        shiller_mult=st.number_input("Шилър: мултипликатор върху среден EPS", 5.0, 40.0, 18.0, 0.5),
        peg_target=st.number_input("Справедлив PEG", 0.2, 3.0, 1.0, 0.1),
        fwd_pe_target=st.number_input("Справедлив Forward P/E", 4.0, 40.0, 14.0, 0.5),
        fcf_growth=st.slider("DCF: ръст на FCF (10 г.)", -0.05, 0.25, 0.05, 0.005),
        wacc=st.slider("DCF: WACC", 0.05, 0.15, 0.09, 0.005),
        terminal_growth=st.slider("DCF: краен ръст", 0.0, 0.04, 0.025, 0.0025),
        ke=st.slider("Банки/застрахователи: изисквана доходност", 0.06, 0.14, 0.09, 0.005),
        div_growth=st.slider("DDM: ръст на дивидента", 0.0, 0.06, 0.03, 0.005),
    )
    st.subheader("Кои методи да влизат в средната")
    use = {
        "EV/EBITDA": st.checkbox("EV/EBITDA", True),
        "Шилър": st.checkbox("Шилър", True),
        "PEG": st.checkbox("PEG", True),
        "Forward P/E": st.checkbox("Forward P/E", True),
        "DCF": st.checkbox("DCF", True),
        "P/B x ROE (вместо EV/EBITDA)": st.checkbox("P/B x ROE (банки)", True),
        "DDM (вместо DCF)": st.checkbox("DDM (банки)", True),
    }
    g_ovr = st.number_input("Свой ръст на EPS за PEG, % (0 = от Yahoo)", 0.0, 80.0, 0.0, 1.0)

tickers_txt = st.text_input(
    "Тикери (разделени със запетая или интервал)",
    placeholder="AAPL, SHL.DE, ABP.AX, 0700.HK",
    help="Използвай Yahoo тикера, напр. SAP.DE, NESN.SW, ABG.AX",
)
go = st.button("Анализирай", type="primary")

if go and tickers_txt.strip():
    tickers = [t for t in tickers_txt.replace(",", " ").split() if t]
    rows = []
    for tk in tickers:
        with st.spinner(f"{tk}..."):
            try:
                res = build(tk, p, auto, use, (g_ovr / 100.0) if g_ovr else None)
            except Exception as e:  # мрежа, липсващи данни
                st.error(f"{tk}: грешка при зареждане ({e})")
                continue
        if res is None:
            st.warning(f"{tk}: няма данни от Yahoo (провери тикера).")
            continue
        row_, ex = res
        rows.append(row_)

        st.subheader(f"{row_['Тикер']} — {row_['Компания']}")
        c = st.columns(4)
        c[0].metric("Цена (USD)", f"{row_['Цена (USD)']:.2f}", ex["fx_note"])
        fair = row_["Средна справедлива (USD)"]
        c[1].metric("Справедлива (USD)", "n/a" if fair is None else f"{fair:.2f}",
                    None if row_["Потенциал"] is None else f"{row_['Потенциал']:+.1%}")
        c[2].metric("Заключение", row_["Заключение"])
        c[3].metric("Ниво на риск", row_["Ниво на риск"])
        if ex["financial"]:
            st.info("Финансова компания: EV/EBITDA и DCF не са приложими. "
                    "Използвани са P/B x ROE и DDM; нетен дълг, ROIC и ликвидност са n/a.")
        if ex["price_ccy"] != "USD" or ex["fin_ccy"] != ex["price_ccy"]:
            st.caption(f"Валута на листинг: {ex['price_ccy']}, на отчетите: {ex['fin_ccy']}. "
                       "Всичко е превалутирано в USD по днешния курс.")
        tbl = pd.DataFrame(
            [(k, None if v is None else v * ex["to_usd"]) for k, v in ex["vals"].items()],
            columns=["Метод", "Стойност (USD)"],
        )
        st.dataframe(tbl, hide_index=True, use_container_width=True)
        pp = ex["params"]
        with st.expander("Използвани параметри" + (" (автоматични)" if auto else " (ръчни)")):
            st.write(
                f"Сектор: {ex['sector']} · EV/EBITDA {pp.ev_ebitda_mult:.1f}x · "
                f"Forward P/E {pp.fwd_pe_target:.1f}x · Шилър {pp.shiller_mult:.1f}x · "
                f"PEG {pp.peg_target:.1f} · DCF начален ръст {pp.fcf_growth:.1%}, "
                f"WACC {pp.wacc:.1%}, краен ръст {pp.terminal_growth:.1%}"
            )

    if rows:
        df = pd.DataFrame(rows, columns=V.COLUMNS)
        st.subheader("Редове за таблицата")
        st.dataframe(df, hide_index=True, use_container_width=True)
        buf = io.StringIO()
        df.to_csv(buf, index=False)
        st.download_button("Свали CSV", buf.getvalue(), "ocenka.csv", "text/csv")

        # по желание: директен запис в Google Sheets (нужен service account в secrets)
        if "gcp_service_account" in st.secrets:
            if st.button("Добави в Google Sheets"):
                import gspread
                gc = gspread.service_account_from_dict(dict(st.secrets["gcp_service_account"]))
                ws = gc.open_by_key(SHEET_ID).worksheet(SHEET_TAB)
                ws.append_rows(df.fillna("").values.tolist(), value_input_option="USER_ENTERED")
                st.success("Добавено.")
        else:
            st.caption("За директен запис в Google Sheets добави service account в "
                       ".streamlit/secrets.toml (виж README).")

st.divider()
st.caption("Приложението не прави бик/мечка/макро анализ и не чете новини: това са качествени "
           "преценки, за които е нужен AI. Риск скалата е моя, не е кредитен рейтинг.")
