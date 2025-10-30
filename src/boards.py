"""
看板格式化工具。
"""

from __future__ import annotations

from .signals import SignalOutput


def format_signal_board(output: SignalOutput) -> str:
    return (
        f"{output.ts_utc}  "
        f"obi={output.obi:.4f}  "
        f"microprice_delta={output.microprice_delta_bps:.2f}bp  "
        f"vol_spike={output.vol_spike:.3f}  "
        f"donchian_break={output.donchian_break}  "
        f"composite={output.composite_score:.2f}  "
        f"decision={output.decision}\n"
    )

