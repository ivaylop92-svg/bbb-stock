"""Чисти функции за оценка на акции (без интернет и без Streamlit).

Всички суми са в валутата на листинга; превалутирането в USD става в app.py.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean
from typing import Optional


@dataclass
class Params:
    ev_ebitda_mult: float = 10.0      # справедлив EV/EBITDA
    shiller_mult: float = 18.0        # CAPE-подобен P/E върху средния EPS
    peg_target: float = 1.0           # справедлив PEG
    fwd_pe_target: float = 14.0       # справедлив Forward P/E
    fcf_growth: float = 0.05          # ръст на FCF (10 г.)
    wacc: float = 0.09
    terminal_growth: float = 0.025
    # банки / застрахователи
    ke: float = 0.09                  # изисквана доходност (DDM)
    div_growth: float = 0.03
    pb_per_roe: float = 1.0           # справедлив P/B = ROE/ke * тази стойност


# Базов EV/EBITDA по сектор (Yahoo sector). Груби ориентири, не са факт.
SECTOR_EV = {
    "Technology": 18, "Healthcare": 12, "Consumer Defensive": 12, "Consumer Cyclical": 11,
    "Energy": 6, "Basic Materials": 7, "Industrials": 12, "Utilities": 10,
    "Real Estate": 15, "Communication Services": 11, "Financial Services": 10,
}


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def auto_params(sector: Optional[str], growth: Optional[float], beta: Optional[float]) -> Params:
    """Параметри, изведени от сектора, очаквания ръст на EPS и бетата.

    growth е част (0.20 = 20%). Висок ръст => по-високи мултипликатори и по-висок
    начален ръст на DCF, който линейно пада към дългосрочния.
    """
    g = _clamp(growth if growth is not None else 0.05, 0.0, 0.5)
    b = beta if beta is not None else 1.0
    wacc = _clamp(0.043 + b * 0.05, 0.07, 0.12)
    return Params(
        ev_ebitda_mult=SECTOR_EV.get(sector or "", 11) * (1 + g),
        shiller_mult=_clamp(14 + 40 * g, 14, 30),
        peg_target=1.0,
        fwd_pe_target=_clamp(11 + 60 * g, 9, 35),
        fcf_growth=_clamp(g, 0.03, 0.25),
        wacc=wacc,
        terminal_growth=0.025,
        ke=wacc,
        div_growth=0.03,
    )


def safe_div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b in (None, 0):
        return None
    return a / b


def ev_ebitda_value(ebitda, net_debt, shares, mult) -> Optional[float]:
    if not ebitda or ebitda <= 0 or not shares:
        return None
    return (mult * ebitda - (net_debt or 0.0)) / shares


def shiller_value(eps_history: list[float], mult: float) -> Optional[float]:
    """Среден EPS от наличните години x мултипликатор (груба оценка, не е истински CAPE)."""
    vals = [e for e in eps_history if e is not None]
    if len(vals) < 3:
        return None
    avg = mean(vals)
    return avg * mult if avg > 0 else None


def peg_value(fwd_eps, growth, peg_target) -> Optional[float]:
    """growth е част (0.12 = 12%). Справедлив P/E = peg_target * growth*100, таван 30."""
    if not fwd_eps or fwd_eps <= 0 or growth is None or growth <= 0:
        return None
    fair_pe = min(peg_target * growth * 100.0, 30.0)
    return fair_pe * fwd_eps


def forward_pe_value(fwd_eps, target_pe) -> Optional[float]:
    if not fwd_eps or fwd_eps <= 0:
        return None
    return fwd_eps * target_pe


def dcf_value(fcf, net_debt, shares, growth, wacc, terminal_g, years=10, fade=False) -> Optional[float]:
    """fade=True: растежът пада линейно от `growth` до `terminal_g` през годините."""
    if not fcf or fcf <= 0 or not shares or wacc <= terminal_g:
        return None
    pv, f = 0.0, fcf
    for t in range(1, years + 1):
        g_t = growth + (terminal_g - growth) * (t - 1) / (years - 1) if fade else growth
        f *= 1 + g_t
        pv += f / (1 + wacc) ** t
    tv = f * (1 + terminal_g) / (wacc - terminal_g)
    pv += tv / (1 + wacc) ** years
    return (pv - (net_debt or 0.0)) / shares


def ddm_value(dps, ke, g) -> Optional[float]:
    if not dps or dps <= 0 or ke <= g:
        return None
    return dps * (1 + g) / (ke - g)


def pb_roe_value(book_per_share, roe, ke, k=1.0) -> Optional[float]:
    if not book_per_share or book_per_share <= 0 or roe is None or roe <= 0:
        return None
    return book_per_share * (roe / ke) * k


def combine(values: dict[str, Optional[float]], use: dict[str, bool]) -> Optional[float]:
    vals = [v for k, v in values.items() if v is not None and use.get(k, True)]
    return mean(vals) if vals else None


def verdict(potential: Optional[float]) -> str:
    if potential is None:
        return "n/a"
    if potential > 0.10:
        return "Подценена"
    if potential < -0.10:
        return "Надценена"
    return "Около справедливата цена"


def risk_rating(net_debt_ebitda, coverage, current_ratio, beta, roic, financial=False) -> str:
    """Моя скала (не е кредитен рейтинг от агенция)."""
    pts = 0
    if not financial:
        if net_debt_ebitda is not None:
            pts += 2 if net_debt_ebitda > 3 else 1 if net_debt_ebitda > 1.5 else 0
        if coverage is not None:
            pts += 2 if coverage < 3 else 1 if coverage < 6 else 0
        if current_ratio is not None and current_ratio < 1:
            pts += 1
    if beta is not None:
        pts += 1 if beta > 1.3 else 0
    if roic is not None and roic < 0.08:
        pts += 1
    scale = ["Нисък (AA)", "Нисък (A)", "Умерен (BBB+)", "Умерен (BBB)",
             "Висок (BB+)", "Висок (BB)", "Висок (BB-)"]
    return scale[min(pts, len(scale) - 1)]


COLUMNS = [
    "Дата", "Тикер", "Компания", "Валута на листинга", "Цена (USD)",
    "EV/EBITDA (USD)", "Шилър (USD)", "PEG (USD)", "Forward P/E (USD)", "DCF (USD)",
    "Средна справедлива (USD)", "Потенциал", "Заключение", "Нетен дълг (млрд USD)",
    "ROIC", "Ликвидност (текуща)", "Ръст EPS миналата година",
    "Очакван ръст EPS текуща година", "Очакван ръст EPS следваща година",
    "Целева цена анализатори (USD)", "Потенциал по анализатори",
    "Препоръка анализатори", "Ниво на риск",
]

REC_MAP = {
    "strong_buy": "Силно купувай", "buy": "Купувай", "hold": "Дръж",
    "underperform": "Продавай", "sell": "Продавай", "none": "n/a",
}
