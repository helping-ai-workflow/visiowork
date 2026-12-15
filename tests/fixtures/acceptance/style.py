"""Look of the W / P waveform pages: lane colours + weights, source / destination groups, title, note box.

Applied to a WaveDoc before it is emitted as WaveDrom (so the page is imported through the normal `wave import --wavedrom`).
pulse_a orange, toggle_a blue, pulse_b red and heavier, everything else black.
"""
from __future__ import annotations

HI = 1.75
COLORS = {
    "pulse_a": ("orange", HI), "toggle_a": ("blue", HI), "toggle_b": ("blue", None), "toggle_b_q": ("blue", None),
    "pulse_b": ("red", HI),
}
SOURCE = {"clk_a", "rst_a_n", "pulse_a", "toggle_a"}
GROUP_COLORS = {"source": "blue", "destination": "green"}


def decorate(doc, title: str, note: str) -> None:
    for ln in doc.lanes:
        col, wt = COLORS.get(ln.name, (None, None))
        ln.color, ln.weight = col, wt
        ln.group = ["source" if ln.name in SOURCE else "destination"]
    doc.group_colors = dict(GROUP_COLORS)
    doc.title, doc.note = title, note


W_NOTES = {
    "W1": "基準情境。每個 pulse_a 讓 toggle_a 翻轉一次；clk_b 端的 synchronizer 把翻轉帶過來，toggle_b 與前值 toggle_b_q 不同的那一拍就是 pulse_b。\n"
          "4 個 pulse_a，剛好 4 個 pulse_b；pulse_b 比 pulse_a 晚 2 到 3 個 clk_b。",
    "W2": "只 reset clk_a 這一側，而且 toggle_a 當時是 0：toggle_a 被拉回 reset 值 1，clk_b 端把這個上升也當成一次翻轉，多出 1 個 pulse_b（沒有對應的 pulse_a）。\n"
          "2 個 pulse_a，3 個 pulse_b。這是 toggle 型 pulse synchronizer 的已知限制：兩個 domain 的 reset 必須一起放。",
    "W3": "兩個 domain 一起 reset（clk_b 端的 reset 範圍涵蓋 clk_a 端）：toggle_a 與 toggle_b、toggle_b_q 都回到 1，沒有多餘的翻轉。\n"
          "reset 放開後的 pulse_a 正常送達。2 個 pulse_a，2 個 pulse_b。",
    "W4": "clk_b 停住（灰色區）時 clk_a 這一側 reset：toggle_a 當時是 0，被拉回 reset 值 1，但 clk_b 沒有邊緣，destination 看不到。\n"
          "clk_b 恢復後才看到這個上升，多出 1 個 pulse_b（沒有對應的 pulse_a）。2 個 pulse_a，3 個 pulse_b。",
    "W5": "clk_a 停住（灰色區）時 clk_b 這一側 reset：非同步 reset 不需要 clk_b 邊緣就能把 toggle_b、toggle_b_q 拉回 1。\n"
          "reset 放開後 toggle_a 還是 0，和 reset 值不同，所以多出 1 個 pulse_b。2 個 pulse_a，3 個 pulse_b。",
    "W6": "兩邊的 reset 在時間上交疊，clk_a 端先放開，clk_b 端後放開。clk_a 端拉回 1 的那個上升發生在 clk_b 端 reset 之前還沒被取樣完，之後 destination 又被 reset 蓋掉，沒有多餘的翻轉。\n"
          "2 個 pulse_a，2 個 pulse_b。",
    "W7": "兩個 pulse_a 的間隔（10 ns）比一個 clk_b 週期（12 ns）短：toggle_a 在兩次 clk_b 取樣之間翻了兩次又翻回來，destination 一次都沒看到。\n"
          "這是前提「pulse 之間至少隔 3 個 clk_b」被違反的結果：這兩個 pulse 遺失，不會變成假的 pulse_b。3 個 pulse_a，1 個 pulse_b。",
}


def p_note(hb: int, n_trig: int, name: str) -> str:
    return (f"RTL 模擬（Verilator）：clk_b 週期 {2 * hb} ns（clk_a 為 10 ns），pulse_a {n_trig} 個，pulse_b 也是 {n_trig} 個（沒有遺失、沒有多出）。\n"
            "pulse_a 之間隔了至少 3 個 clk_b，所以每次翻轉都被 synchronizer 看到。")


P_TITLES = {
    "P1": "P1 clk_b 較慢（14 ns），5 個 pulse",
    "P2": "P2 clk_b 較快（6 ns），6 個 pulse，間隔 30 ns",
}


def w_note(name: str) -> str:
    return W_NOTES[name]
