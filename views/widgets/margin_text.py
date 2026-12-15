"""Margin and mark-up wording shared by the screens where prices are entered."""
import config.styles as styles
from config.constants import GP_WARN_THRESHOLD, GP_BAD_THRESHOLD
from utils.calculations import gross_profit_pct, markup_pct


def margin_html(sell_inc, cost_ex, tax_rate) -> str:
    """Margin (share of the sell price), mark-up (on cost) and profit ex GST."""
    margin = gross_profit_pct(sell_inc, cost_ex, tax_rate)
    if margin is None:
        return f"<b style='color:{styles.CLR_GP_NONE}'>--</b>"
    markup = markup_pct(sell_inc, cost_ex, tax_rate)
    if markup is None:
        return f"<b style='color:{styles.CLR_GP_NONE}'>No cost entered</b>"
    colour = (styles.CLR_GP_OK   if margin >= GP_WARN_THRESHOLD else
              styles.CLR_GP_WARN if margin >= GP_BAD_THRESHOLD  else
              styles.CLR_GP_BAD)
    profit = sell_inc / (1 + (tax_rate or 0.0) / 100) - cost_ex
    return (f"<b style='color:{colour}'>Margin {margin:.1f}%  ·  Mark-up {markup:.1f}%</b>"
            f"  ·  ${profit:.2f} ex GST")
