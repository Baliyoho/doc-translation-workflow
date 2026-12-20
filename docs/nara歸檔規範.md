# NARA 歸檔規範 — 美國國家檔案命名與編號原則

> 最後更新：2026-12-20（建立）

本檔整理美國國家檔案與紀錄管理局（National Archives and Records Administration，NARA；[www.archives.gov](https://www.archives.gov/) 與 [catalog.archives.gov](https://catalog.archives.gov/)）的檔案著錄層級、編號系統、官方引用格式與數位化命名規則，作為本專案解析 NARA 原檔路徑、設計結構化 metadata 與撰寫史料引用的參考依據；本專案自身的資料庫結構與切分規則見 [docs/workflow-design.md](workflow-design.md)。

## 1. 核心檔案學原則

NARA 的歸檔結構遵循兩項核心檔案學原則，而非依現代主題統一重編：

- **來源原則（Provenance / Respect des fonds）**：檔案按**原本產生的聯邦政府機關**分群保存，不跨機關打散重組。
- **原次序原則（Original Order）**：盡量維持原機關當年使用這批檔案時的排列順序與案卷編號。

因此，NARA 並無單一全域流水號，而是由「知識著錄層級」、「線上目錄識別碼」、「實體調卷座標」與「原機關檔號」四套體系並行運作。

## 2. 知識著錄層級（Archival Hierarchy）

線上目錄（National Archives Catalog，`catalog.archives.gov`）採嚴格的「上層包含下層」父子樹模型，每個子節點只有單一直屬父節點並繼承上層脈絡：

| 層級 | 英文名稱 | 定義與角色 | 常見範例 |
|---|---|---|---|
| **全宗／檔案群** | **Record Group (RG)**<br>（民間／總統圖書館稱 **Collection**） | 最高行政層級，對應主要聯邦政府機構或獨立單位 | `RG 59`（國務院一般檔案）<br>`RG 84`（駐外使領館）<br>`RG 469`（美國對外援助機構，含 MSA/FOA/ICA）<br>`RG 286`（USAID） |
| **系列** | **Series** | 同一機關內、按同一套歸檔制度或同一項業務活動累積而成的一組檔案；為 NARA 編目核心骨幹 | *Central Decimal Files, 1955–1959*<br>*Subject Files Relating to Taiwan (Formosa)* |
| **案卷／檔案夾** | **File Unit** | 系列底下的具體卷宗、資料夾、案卷或裝訂冊；大量文字檔案掃描圖檔常直接掛載於此層 | 特定 Folder 標題、十進位檔號或個案卷 |
| **單件** | **Item** | 不可再分的單一文件（單封電報、備忘錄、照片、地圖等） | 單張照片或單份電報 |

> 實務上並非所有檔案皆著錄至 `Item` 層；紙本文字檔案常僅編目至 `Series` 或 `File Unit` 層。

## 3. 四類常見編號系統

### 3.1 National Archives Identifier（NAID）— 線上目錄永久識別碼

- 由 `catalog.archives.gov` 自動配發的純數字全站唯一識別碼（舊稱 **ARC Identifier**）。
- **每一著錄層級各自擁有獨立 NAID**：同一個案卷的 RG、Series、File Unit、Item 與數位物件各對應不同編號。
- 永久網址固定為 `https://catalog.archives.gov/id/<NAID>`，是線上檢索與數位引用最精準的鍵值。

### 3.2 RG ＋ HMS/MLR Entry Number ＋ Box — 實體調卷座標

在 NARA 實體閱覽室（例如馬里蘭州 College Park 的 Archives II，簡稱 NACP）調閱實體箱件時，依下列三組座標定位：

- **Record Group（RG）**：全宗號。
- **HMS / MLR Entry Number（條目號）**：NARA 內部館藏管理系統 **HMS**（Holdings Management System，前身為 **MLR** Master Location Register）配發給特定 `Series` 的定位號。
  - 常見前綴包含 `A1`、`P`、`PI-xxx`（Preliminary Inventory）、`UD`、`UD-WW`、`UD-UP`、`NM`、`NC` 等，代表當初登錄的目錄類型或館內整編批次。
  - 前綴無需由研究者自行拆解，但對館方系統屬唯一索引，**記錄與引用時須連同前綴完整保留**（例：`Entry A1 1077B`、`Entry UD-UP 39`）。
- **Box / Container（箱號）與 Folder（資料夾）**：同一組 `RG + Entry` 內由 `Box 1` 起編，跨 Entry 會重複，不可單獨記錄 Box 號。

### 3.3 原機關歸檔編號與 Local Identifier

- **原機關歸檔制度（Agency Filing System）**：常見於冷戰外交與美援史料：
  - **Central Decimal File**（國務院 1910–1963）：`主題十進位碼/日期`，例 `793.00/5-1258`。
  - **Subject-Numeric File**（國務院 1963 起）：`類別縮寫 細目 國別`，例 `POL 23-8 CHINAT`。
  - **Lot Files**：機關業務單位整批移交之專題卷，例 `Lot 60 D 330`。
- **Local Identifier**：館藏保管單位沿用的舊編碼，常見於靜態照片、地圖與影片特藏（例：`111-SC-12345`、`79-AR-82`）。

### 3.4 Microfilm Publication Number（微捲出版號）

- 早期縮微膠捲化所配發之編號，常見前綴為 `M`（主要公開出版微捲）、`T`（補充或特定調閱微捲）、`A`／`P`，搭配捲號 `Roll`（例：`M1467, Roll 3`）。

## 4. 官方標準引用格式（GIL No. 17）

依 NARA 一般資訊手冊 **General Information Leaflet No. 17**（*Citing Records in the National Archives of the United States*），文字檔案標準引用採**由細到粗、分號分隔**：

```text
[單件描述（作者、收件人、日期）]; [卷宗／資料夾／箱號]; [系列名稱（含 Entry Number）]; [次級單位（若有）]; [全宗名稱與 RG 編號]; [館藏機構與地點]。
```

範例：

> Memorandum, K. Y. Yin to ICA Mission, May 12, 1958; Folder "Sugar Export Policy", Box 12; Entry UD 1396, Subject Files, 1955–1960; Records of the U.S. Foreign Assistance Agencies, **Record Group 469**; National Archives at College Park, College Park, MD. *(若有線上目錄可另附 NAID)*

## 5. 數位化檔案與資料夾命名規範（36 CFR Part 1236）

依 NARA 電子紀錄移交與數位化指引（36 CFR Part 1236 及 NARA 1550 等規範）：

1. **允許字元**：僅使用英數（`A-Z`、`a-z`、`0-9`）、底線（`_`）與連字號（`-`）；避免空白與特殊字元（`&`、`%`、`*`、`#` 等）。
2. **句點限制**：檔名僅於副檔名前保留單一句點（`.`）；資料夾名稱不使用句點。
3. **路徑長度**：完整路徑（含所有上層資料夾與檔名）不超過 **255 字元**，單一檔名建議維持在 **100 字元**以內。
4. **階層與補零流水號**：目錄樹應對應來源歸檔階層（`RG` → `Series / Entry` → `Box` → `Folder`），多頁影像採 `[主識別碼或案卷代碼]_[補零流水頁碼].[ext]`，並於 metadata 記錄父層 `NAID`。

## 6. 本專案結構化 Metadata 欄位對應建議

若後續於 [docs/workflow-design.md](workflow-design.md) 的 `documents.metadata_json` 啟用 NARA 專屬檢索篩選欄位，建議將「實體調卷座標」與「目錄／原機關識別碼」分離儲存，不混塞於單一扁平字串：

| 類別 | 建議鍵名 | 說明與範例 |
|---|---|---|
| 實體調卷座標 | `rg` | 全宗號，如 `RG 469`、`RG 59` |
| 實體調卷座標 | `entry` | HMS/MLR 條目號（含前綴），如 `UD 1396`、`A1 500` |
| 實體調卷座標 | `box` | 實體箱號，如 `Box 12` |
| 實體調卷座標 | `folder` | 箱內原資料夾名稱或編號 |
| 實體調卷座標 | `repository` | 館藏地點，如 `NACP`（College Park） |
| 目錄／原機關識別 | `naid` | 純數字 NAID，可直接組合 `catalog.archives.gov/id/<naid>` |
| 目錄／原機關識別 | `agency_file_no` | 原機關檔號（十進位檔號、Subject-Numeric 或 Lot 號） |
| 目錄／原機關識別 | `microfilm` | 微捲出版號與捲號（若有），如 `M1467 Roll 3` |
| 時間範圍 | `date_start` / `date_end` | 文件年代起迄（ISO 日期或年份），供年代區間篩選 |
