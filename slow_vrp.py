"""Offline one-spread diagnostics only. Never opens a paper or brokerage position."""
from decimal import Decimal as D


def sizing(credit, capital=5000):
    credit = D(str(credit))
    if not 0 < credit < 5 or capital <= 0:
        raise ValueError("invalid credit or capital")
    loss = (5 - credit) * 100
    # Reserve both entry and exit commissions even if held to settlement.
    reserve = loss + 4
    return dict(max_loss=loss, reserved=reserve, risk_pct=100 * reserve / D(str(capital)),
                eligible={pct: reserve <= D(str(capital)) * pct / 100 for pct in (1, 2)},
                minimum_nav={pct: reserve * 100 / pct for pct in (1, 2)})


def observe(credit, debit, dte):
    """One observed executable close. Gaps must be supplied explicitly as None."""
    sizing(credit)
    if debit is None:
        return {"gap": True}
    c, d = D(str(credit)), D(str(debit))
    if d < 0 or dte < 0 or (dte == 0 and d > 5):
        raise ValueError("invalid mark")
    reason = ("settlement" if dte == 0 else "profit" if d <= c / 2
              else "loss" if d >= 2*c else "time" if dte <= 21 else None)
    fees = 2 if dte == 0 else 4
    return dict(gap=False, reason=reason, fees=fees, net=(c-d)*100-fees,
                exceeds_reserve=(d-c)*100+fees > sizing(c)["reserved"])
