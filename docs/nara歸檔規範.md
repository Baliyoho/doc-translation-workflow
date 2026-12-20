# NARA 歸檔規範 — 著錄層級、編號判讀與史料引用

> 最後更新：2026-12-20（依官網實查補註雙軌 M:N 交叉參照、數位物件掛載層級與互動對照圖連結）

**查到 Box 231，只能確定線索指向某個箱號。** NARA 目錄的著錄最細可到單件（Item），實際查到的最細一筆可能只到系列（Series）。箱子、實體資料夾、單份公文及每張掃描圖都不保證有獨立的單件編號。[官方目錄指南](https://www.archives.gov/research/genealogy/catalog-guide) · [容器欄位定義](https://www.archives.gov/research/catalog/lcdrg/elements/container-id)

本檔供判讀美國國家檔案與紀錄管理局（NARA）館藏及撰寫引文。第 1 至 5 節整理官方資料，第 6 節說明本專案的使用方式與欄位建議。現行資料結構見[工作流設計](workflow-design.md)。

## 1. 先分清楚要找的是什麼

| 研究問題 | 優先查找 | 可確認的事 |
|---|---|---|
| 這批資料來自哪裡？ | 建檔機關、Record Group 或 Collection、Series | 來源脈絡與歸檔方式 |
| 目錄有沒有單獨描述這份文件？ | Catalog 的著錄層級、標題、上層紀錄、NAID | 官方描述涵蓋的範圍 |
| 到館要調哪一箱？ | 保管館址、RG、系列名稱、Entry、Box、調閱指南 | 實體位置線索 |
| 如何在箱內找到這份公文？ | 資料夾原題、原機關檔號、日期、作者、收件人 | 區分同箱甚至同日的文件 |
| 如何回到某一張影像？ | 所屬目錄紀錄、數位物件識別碼、影像順序或頁碼 | 數位副本中的具體位置 |

NARA 按來源原則保留建立或管理紀錄的機關脈絡，並盡量維持原來的排列方式。一個 RG 可包含相關機關的紀錄，RG 號也不代表年代。研究者自行建立的主題資料夾不能單獨證明官方系列或原始排列。[NARA 對 Record Group 的說明](https://www.archives.gov/research/guide-fed-records/index-numeric/concept.html)

## 2. 官方目錄如何分層

> **互動對照圖**：[NARA 官方目錄系統 × 實體庫房與調卷（交互關係圖）](diagrams/nara-hierarchy.html)——以瀏覽器離線開啟，對照實體館藏唯一共用的 RG／Collection，以及其下 Catalog 邏輯著錄與 HMS 實體調卷（Entry、Box／Container ID、Folder）之間的 M : N 交叉參照與官網實測範例。

依 [National Archives Catalog 資料模型](https://www.archives.gov/research/data-model)，系列隸屬 Record Group 或 Collection。以下是可能的著錄路徑，實際紀錄可以停在中間任一層。

```text
Record Group 或 Collection
└── Series
    ├── File Unit
    │   └── Item
    └── Item（直接隸屬 Series）
```

| 層級 | 判讀要點 |
|---|---|
| Record Group（RG，全宗／檔案群） | 以編號管理的檔案群，例如 RG 59、RG 469。RG 編號與該筆目錄紀錄的 NAID 分開記錄。 |
| Collection（收藏集） | 與 RG 並列的上層類型。依目錄所列類型與名稱著錄，不能由保管館址推定類型。 |
| Series（系列） | 依建檔制度、業務活動或其他共同關係形成的一組紀錄。目錄以系列為主要描述單位，查到系列不能推定卷、件都已編目。 |
| File Unit（案卷） | 按內容或歸檔關係組成的一組文件。一件個案可分裝在數個實體 Folder，仍只著錄為一個 File Unit。 |
| Item（單件） | 獨立描述的最小檔案單位，例如一封信、一份多頁報告或一張照片。多頁報告可以只有一筆 Item。 |

**Box、Folder 和掃描頁不構成固定的目錄層級。** 箱子是容器，資料夾是實體分裝方式。資料夾標題出現在清冊中，未必能在 Catalog 找到獨立的 File Unit。依 LCDRG 規格，數位物件（Digital Object）掛載於 File Unit 或 Item，不直接掛在 Series 上；一卷有多張掃描圖亦不能證明每張圖都已逐件著錄。[File Unit 定義](https://www.archives.gov/research/data-model/file-unit.html) · [數位物件描述](https://www.archives.gov/research/catalog/lcdrg/elements/object-description) · [數位物件識別碼](https://www.archives.gov/research/catalog/lcdrg/elements/object-identifier)

## 3. 編號的用途與限制

### 3.1 目錄識別碼（National Archives Identifier，NAID）

NAID 用來辨識目錄中的特定紀錄。先讀該筆的 **Level of Description**，再判斷這個號碼指向系列、案卷或單件。描述頁可用 `https://catalog.archives.gov/id/<NAID>` 查閱。數位物件也可能有自己的識別碼，單看片號、網址中的數字或檔名無法判定著錄層級。[官方目錄操作說明](https://www.archives.gov/research/catalog/help/using) · [NARA 對 NAID 的說明](https://www.archives.gov/files/calendar/genealogy-fair/2021-06-08-kluskens-handout.pdf#page=1)

| 查到的證據 | 可以記錄 | 仍未確認 |
|---|---|---|
| 只有系列描述和箱單 | Series NAID、清冊所列箱號及範圍 | 個別案卷與單件的 NAID |
| 案卷描述下有整卷掃描圖 | File Unit NAID、影像位置，另記查到的上層資訊 | 圖中各份公文是否有獨立 Item |
| 有獨立 Item 描述 | Item NAID 及其實際上層 | 若直接隸屬 Series，無須虛構 File Unit |
| 只有研究者拍攝的照片和路徑 | 原檔名、可辨認的封套文字與來源線索 | 各層 NAID，待核對目錄 |

「未查到」與「確認沒有」應分開。找不到單件時，可從系列頁往下搜尋，再查看附屬清冊或向保管單位查詢。不能把 Series NAID 填進每份文件的 Item NAID 欄。

### 3.2 Entry、Box、Folder 與其他館方編號

| 名稱 | 含義與記錄方式 |
|---|---|
| Inventory Entry Number | 某份館藏清冊或初步清冊中的條目號。連同清冊名稱或代碼保存。 |
| HMS/MLR Entry Number | 館藏管理系統中的條目識別資訊，由檢索工具代碼與條目號等部分組成。完整保留前後綴，例如 `A1 1077B`。在 Catalog 記於可重複的 Variant Control Number，與 Series 呈 M : N 交叉參照（例如 RG 59 NAID 2363845 同時掛 `A1 3118A`、`A1 3118B`；RG 84 現行 `UD 2312` 同時對應 `1596905` 與 `1597035`），不可視為系列 NAID。 |
| Container ID | 可出現在 Series、File Unit 或 Item 描述中的容器欄位，可指箱、裝訂冊或膠片罐。照錄箱標及範圍，不能假定一律從 1 起編或號碼連續。 |
| Folder | 保存封套原題、日期範圍及實際標出的號碼。只有名稱也可定位，勿拿自訂排序號充當館方編號。 |
| Local Identifier | 保管單位為調閱特定資料指定的識別碼，可能在不同單位重複。與館別、系列和原值一起記。 |
| Accession Number | 識別一批移交 NARA 法定保管的檔案，不能當成其中某件公文的編號。 |

依據：[NARA 編號辨識指南](https://narations.blogs.archives.gov/2010/04/30/what-do-all-those-numbers-associated-with-nara-records-mean/) · [其他控制號類型](https://www.archives.gov/research/catalog/lcdrg/authority-lists/variant-control-number-type) · [Container ID](https://www.archives.gov/research/catalog/lcdrg/elements/container-id) · [Local Identifier](https://www.archives.gov/research/catalog/lcdrg/elements/local-identifier) · [Accession Number](https://www.archives.gov/research/catalog/lcdrg/elements/accession-number)

**箱單和資料夾清單的精度不同。** Container List 可能只列一箱的起訖標題。Folder List 可列各資料夾標題及所在箱號。兩者都是檢索工具（Finding Aids）。即使清單逐夾列出，也不能據此替每夾配發 NAID。實際調閱所需資訊以保管單位指示為準。[Container List 定義](https://www.archives.gov/research/catalog/lcdrg/elements/container-list) · [文字檔案移交清冊說明](https://www.archives.gov/records-mgmt/accessioning/finding-aid.html)

### 3.3 原機關檔號

先確認使用哪個機關、哪個時期的歸檔制度。下列是美國國務院 RG 59 的例子，不能套用到所有美援檔案。

- **Central Decimal Files（1910–1963）**。1944 年 6 月改制前，斜線後通常是類目內的順序號，例如 `711.1215/462`。改制後以文件日期編號，例如 `851.00/11-2049`，同日多件可能同號。較早的文件若在改制後才歸檔，也可能使用新制。[國務院十進位檔案指南](https://www.archives.gov/research/foreign-policy/state-dept/rg-59-central-files/1910-1963)
- **Subject-Numeric Files（1963–1973）**。按主題代碼、細目及地區等線索查找。1973 年電報等紀錄開始轉入另一套系統，應按日期和文種核對。[主題數字檔案指南](https://www.archives.gov/research/foreign-policy/state-dept/rg-59-central-files/1963-1973)
- **Lot Files**。國務院各業務單位自行維護的分散檔案。記錄原單位、Lot 號與卷夾題名，別把 Lot 號當作單件公文號。[國務院分散檔案指南](https://www.archives.gov/research/foreign-policy/state-dept/rg-59-decentralized-files)

### 3.4 微捲出版號與捲號

微捲出版號識別整套出版品，Roll 或 Fiche Number 定位其中的一捲或一片。保留出版號前綴及捲號，有影格號或頁碼時一併記錄。例：`M-973` 是出版號，不能只憑 `M` 或 `T` 推斷開放權限。[NARA 微捲申請表](https://www.archives.gov/files/research/order/natf-36.pdf) · [捲號定義](https://www.archives.gov/research/catalog/lcdrg/elements/microform-roll-number)

## 4. 史料引用與回查

依 [NARA General Information Leaflet No. 17，第 2–4 頁](https://www.archives.gov/files/publications/general-info-leaflets/17-citing-records.pdf#page=4)，文字檔案通常從具體文件寫到保管機構，依現有資訊選用項目。**只寫 RG 和 Box 不足以定位**，同一 RG 中可能重複使用箱號，同名系列也可能分屬不同單位。

以下是整理研究筆記用的欄位順序，方括號內是待填內容。

```text
[文種、題名或作者致收件人、日期及原檔號]；
[卷夾原題、箱號、卷頁或其他定位資訊]；
[系列正式名稱、年代及可核實的 Entry]；
[所屬子群或單位，如適用]；
[檔案群全名及 RG 號，或收藏集名稱]；
[保管機構及地點]。
```

線上查閱可另附實際著錄層級、NAID、連結、影像序號及查閱日期。例如只有案卷層紀錄時，寫「案卷 NAID［號碼］，影像第［序號］張，文件原頁碼［頁碼］」。影像次序與原頁碼分開記。只有箱標照片時，先把可見文字列為調查線索，缺漏的正式系列名稱與 Entry 留待查證。

## 5. 數位化與檔名的適用範圍

**聯邦機關移交、館方編目與研究者自行拍攝是不同情境。** 36 CFR Part 1236 的 Subpart E 涵蓋永久性聯邦紀錄數位化，§ 1236.54 處理相關中繼資料。Subpart F 涉及移交中繼資料。檔案名稱、紀錄識別碼與 NARA 目錄的 NAID 各有用途。[NARA 移交中繼資料指引彙整](https://www.archives.gov/records-mgmt/policy/metadata-compiled) · [36 CFR Part 1236 原文](https://www.ecfr.gov/current/title-36/chapter-XII/subchapter-B/part-1236)

[NARA Bulletin 2015-04 附錄 B](https://www.archives.gov/records-mgmt/bulletins/2015/2015-04-appendix-b.html) 提供跨系統移交的**建議命名慣例**。例如完整路徑宜控制在 255 字元內，檔名避免空格，資料夾避免句點，檔名只保留副檔名前的句點，主體可用英文字母、數字、底線和連字號。這些建議不能解讀成所有研究副本都必須改名、單檔名一律限 100 字元，或必須按 RG／Entry／Box／Folder 建目錄。

本專案維持 `source/` 唯讀，保留原始名稱與相對路徑。衍生檔若採補零頁序，是本地排序方式，不能反推 NARA 官方編號。

## 6. 本專案如何記錄與核對

### 6.1 現有分類與證據

查核原始影像、解密章、箱單和官方目錄的實際操作，見 [nara-verify 查核指引](../.claude/skills/nara-verify/SKILL.md)。

閱讀器的左欄「NARA分類」以 `RG → Series → Box` 導覽，方便從調卷線索找到文件，最末顯示 Box 是介面設計。右欄已改為「NARA 著錄與調卷」八格表，權威資料存於 `documents.metadata_json["nara"]` 並同步驅動左樹；人工編修只記錄目前核對狀態，不能據此認定 NARA 已為該文件建立新的官方著錄。

以 `RG469CTSF BOX231` 為例，可先拆出 `RG 469`、`CTSF` 與 `Box 231`。[官方系列 NAID 1742009](https://catalog.archives.gov/id/1742009) 列出 China and Taiwan Subject Files（1948–1961）、HMS/MLR Entry Number `UD 409` 和解密專案號 `NND 917807`（2026-12-20 官網核對其下已建 1,795 筆 File Units，系列頁無獨立 Container List）。這能核實系列與 Entry 的關係。`CTSF` 是本地縮寫，個別文件是否出自該系列的 Box 231，仍需比對下層案卷、原件、箱標或清冊。

現有分類器與右欄八格表可在 `documents.metadata_json` 的 `nara` 物件讀寫 `rg`、`rg_name`、`record_group_naid`、`series_naid`、`series_code`、`series_name`、`file_unit_naid`、`file_unit_title`、`item_naid`、`item_title`、`entry`、`former_entry`、`box`、`folder_title`、`agency_file_no`、`doc_date`、`declass_authority`、`doc_note`、`verification_status`、`source_citation_clue` 及 `inferred_from`。未核實欄位保持空白，解密標記另行保留，不能當作原檔號或 NAID。

### 6.2 其餘建議擴充欄位（未實作）

| 類別 | 建議欄位 | 判讀原則 |
|---|---|---|
| 上層目錄 | `record_group_naid`、`collection_naid` | 依實際上層類型記錄，與 `rg` 分開。 |
| 系列、案卷、單件 | `series_naid`、`file_unit_naid`、`item_naid` | 只填已核對的層級。單一 `naid` 無法表明引用對象。 |
| 實體位置 | `repository`、`entry_type`、`folder_title`、`folder_number` | 配合既有 `entry`、`box` 使用，保留原題與前後綴。 |
| 館方其他編號 | `local_identifier`、`accession_number` | 一併保留指定該號碼的單位及上下文。 |
| 數位影像 | `object_identifier`、`image_index`、`printed_page` | 分別記錄數位物件、線上影像次序與印刷頁碼。 |
| 微捲 | `microfilm_publication`、`roll`、`frame` | 逐層記錄，勿以捲號替代出版號。 |
| 日期 | `date_start`、`date_end` | 只記可確認的精度，僅知年份時不補月日。 |
| 查證依據 | `source_url`、`source_reference`、`checked_at`、`verification_status` | 標明是路徑推斷、箱標所見、清冊所載或目錄查證。不同欄位可有不同依據。 |

一份本地邏輯文件可能包含多份公文，也可能只收錄一卷的部分影像。若涉及多筆官方紀錄，建議逐筆保存來源與對應頁面範圍。跨計畫引用另保留本專案的 `archive_uid`、`document_uid` 及必要的 `page_uid`、`block_uid`，與官方識別碼分開使用。
