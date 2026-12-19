# visiowork

在 Visio 中繪製數位 IC 的可編輯邏輯 schematic、timing waveform 與架構 block diagram（small / large；`block build` 建第一版，之後以 `block add/rm/connect/…` 直接編輯 golden .vsdx），附維護中的 stencil 與機械式 lint。

## 安裝

- Claude Code：`/plugin marketplace add helping-ai-workflow/visiowork`，再 `/plugin install visiowork`
- pi：`pi install git:github.com/helping-ai-workflow/visiowork`（載入 `package.json` 的 `pi.skills`）

不支援 non-editable 的 pip 安裝（主題檔 `stencil/src/_theme.yaml` 要在 plugin 根目錄）：請用 repo checkout 加 `PYTHONPATH=<根目錄>`，或 `pip install -e`。

## 需求

Windows 桌面版 Visio（透過 COM）＋ WSL。

新頁（`page add|size`、`wave import`、`schem build`、`block build`）預設 `--via vsdx`：純 Python（stdlib）直接把頁面寫進 .vsdx，
再由 Visio 無頭開一次（重算、heal、存檔、PNG）；文件在 Visio 開著時拒絕。沒有 Visio 的環境（Linux / CI）只產生檔案，
第一次在 Visio 開啟時自動重算。`--via com` 保留原本經 COM 逐一建立 shape 的路徑；所有編輯指令與 `export` 仍走 COM。

產生的 .vsdx 自帶 visiowork stencil，不需要另外安裝：文件 stencil（Document Stencil）收錄 `visiowork.vssx` 的全部 master，
開檔時 Shapes 窗格會停駐 `visiowork.vssx`（以檔名引用，從圖檔所在資料夾找；產生器會在旁邊放一份，已有同名檔就不覆蓋）。
圖檔單獨搬走時，用「其他圖形 ▸ 顯示文件樣板」打開文件 stencil，內容相同。

### block diagram 的連線

`layout: lanes` / `layout: flow` 的連線由 plugin 自己算並存進檔案（`routes: fixed`），純 Python。算法有兩種（spec 的 `router:` 或 `block build --router`，`build` 會印出用了哪一種）：

- `ports`（預設）：先替每條線的兩端各配一個自己的 port，同一邊的 port 平均分開（至少 0.1 in）、順序不製造交叉，直通的資料線維持同一高度，控制線不佔資料線用的左右邊，再在 port 之間找路。
- `maze`：0.9 的算法，每條線各自找路，端點落在邊上任何空位（幾條線可能擠在同一點）。

同一份 spec 在任何機器上畫出同一張圖：算法不看機器上裝了什麼。

### block diagram 的 port、boundary、跨線弧（0.11）

- `ports:`：訊號的另一端不在這一頁（或同頁但很遠）時，不要為它發明一個方塊，也不要拉長線。在用它的方塊旁（或 container 邊外）放 schematic 的輸入／輸出符號（`PortIn` / `PortOut` / `PortInOut`），短線接到方塊，旁邊寫訊號名與 `peer`（例如 `from pulse_b`）。
- `boundaries:`：跨時脈域是 container 裡的一條垂直虛線，左右各寫一個時脈名（`clk_a (400MHz)` | `clk_b`），不是方塊。
- `jumps: arc | gap | none`：存好路徑的頁（`routes: fixed`）預設寫入跨線弧設定（頁面與每條線），水平線跨過垂直線；弧由 Visio 自己畫，不寫進路徑。

格式見 `visiowork/block/spec.py` 開頭的說明。

## 測試

```
python3 -m pytest -m "not visio and not visio_ui"   # CI / 任何平台
python3 -m pytest -m visio         # 需 Windows Visio，release 前本機執行
```

`-m yosys` 測試需本機安裝 yosys；完整 visio 測試套件需要很長的 timeout（約 2 小時）。

## Testing hygiene

規則：plugin 或測試啟動的 Visio（一律 `Visio.InvisibleApp`）異常結束（timeout、Stop-Process、leak-guard reap、crash）時，
會在 `%LOCALAPPDATA%\Microsoft\Visio\AutoRecover11.ini` 留下 Document Recovery 項目，使用者下次開 Visio 就得一個個按「不儲存」。所以不論誰啟動 Visio 都不能留下 instance 或這類項目：

- 結束 own instance 時先把所有文件 `Saved = $true`、再 `Quit()`；只有掛住的 own PID（已驗證 pid + 建立時間）才 `Stop-Process`。
- `visiowork.com.scrub_recovery()` 只移除路徑在 `%TEMP%\visiowork` 底下的行（其他行逐 byte 不動、保留 CRLF），回傳移除數；`com._run`（每次 `vw.ps1`，含 timeout 路徑）、測試的 `ps()` helper 與 `tests/visio_ui/run.sh` 結束後都會呼叫。
- `tests/visio/conftest.py` 在 session 結束（reap 之後）再 scrub 一次、回報數量，並斷言 `AutoRecover11.ini` 已無 own-root 行，否則 session 失敗。
- 新增會自己啟動 Visio 的腳本或 helper 時，要遵守同一規則（graceful quit → scrub）。
