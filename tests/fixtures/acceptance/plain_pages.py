"""Page 2 (toggle state diagram) and page 3 (reset table): plain shapes (plain shapes are fine here).

The table rows come from model.reset_table().
"""
from __future__ import annotations

from . import model

PAGE_W, PAGE_H = 15.0, 8.5
GRY = "RGB(225,225,225)"


def _t(x1, y1, x2, y2, text, size=10, bold=False):
    return {"t": "text", "x1": x1, "y1": y1, "x2": x2, "y2": y2, "text": text, "size": size, "bold": bold}


def state_page() -> list:
    out = [_t(1.0, 7.7, 14.0, 8.3, "toggle_a 狀態：每個 pulse_a 翻轉一次，reset 回到 1", 16, True)]
    for x, y, s in ((3.0, 5.0, "1"), (8.0, 5.0, "0")):
        out.append({"t": "oval", "x1": x - 0.55, "y1": y - 0.55, "x2": x + 0.55, "y2": y + 0.55, "text": s, "size": 20})
    # glued connectors between the two state ovals (items 1 = "0", 2 = "1")
    for a, b in ((1, 2), (2, 1)):
        out.append({"t": "conn", "a": a, "b": b})
    out += [_t(4.2, 5.6, 6.8, 6.2, "pulse_a"), _t(4.2, 3.8, 6.8, 4.4, "pulse_a"),
            _t(2.0, 3.6, 4.0, 4.1, "reset 值", 10, True),
            _t(9.3, 2.0, 14.5, 7.2,
               "閱讀方式\n"
               "• 實線：pulse_a 讓 toggle_a 翻轉（1→0 或 0→1）。\n"
               "• clk_b 端不看電位，只看 toggle_b 與前值 toggle_b_q 是否不同：\n"
               "  每次翻轉恰好對應 1 個 pulse_b。\n"
               "• 兩個 pulse_a 的間隔要大於 synchronizer 的延遲（約 3 個 clk_b），\n"
               "  否則兩次翻轉會被合併成一次。", 10)]
    return out


def table_page() -> list:
    out = [_t(1.0, 7.7, 14.0, 8.3, "reset 窮舉：只 reset 一側時，toggle_a 當時的值決定會不會多出 pulse_b", 16, True)]
    cols = [(0.6, 3.2), (3.2, 7.4), (7.4, 11.6), (11.6, 13.8)]
    hdr = ["reset 前的 toggle_a", "只 reset clk_a 側\ntoggle_b 看到的變化", "兩個 domain 一起 reset\ntoggle_b 看到的變化", "多出 pulse_b？"]
    y = 7.4
    for (a, b), h in zip(cols, hdr):
        out.append({"t": "rect", "x1": a, "y1": y - 0.8, "x2": b, "y2": y, "text": h, "size": 10, "bold": True, "fill": GRY})
    y -= 0.8
    for row in model.reset_table():
        lvl = str(row["level"])
        vals = [lvl, "toggle_a 0→1，clk_b 端看到變化" if row["spurious"] else "toggle_a 1→1，沒有變化",
                "兩側都回到 1，沒有變化", "有" if row["spurious"] else "無"]
        for (a, b), v in zip(cols, vals):
            out.append({"t": "rect", "x1": a, "y1": y - 0.6, "x2": b, "y2": y, "text": v, "size": 12 if v in ("0", "1") else 10,
                        "bold": v in ("有", "無", "0", "1")})
        y -= 0.6
    out.append(_t(0.6, 1.0, 14.0, 5.4,
                  "說明（理想化，假設沒有 metastability）\n"
                  "1. reset 值是 1：toggle_a 本來就是 1 時，reset 不會改變任何東西。\n"
                  "2. toggle_a 為 0 時只 reset clk_a 側，toggle_a 回到 1，clk_b 端把它當成一次翻轉，多出 1 個 pulse_b。\n"
                  "3. 兩個 domain 一起 reset，toggle_b 與 toggle_b_q 也回到 1，沒有多餘的翻轉。\n"
                  "4. 所以使用這個電路時，兩個 domain 的 reset 要一起放（或在 reset 期間忽略 pulse_b）。\n"
                  "（Python 理想化事件模型的檢查，不是 RTL、也不是 formal。）", 10))
    return out
