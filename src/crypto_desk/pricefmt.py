"""Price formatting that keeps enough digits for cheap coins (DOGE ~0.05) as well as BTC (~48,000)."""


def px(x) -> str:
    """Text: 48,160.50 / 1,441.00 / 60.427 / 0.048643."""
    if x is None:
        return "—"
    x = float(x)
    return f"{x:,.2f}" if abs(x) >= 1000 else f"{x:.6g}"


def sig(x, n: int = 6):
    """Number rounded to n significant figures (for JSON sent to the AI)."""
    return None if x is None else float(f"{float(x):.{n}g}")
