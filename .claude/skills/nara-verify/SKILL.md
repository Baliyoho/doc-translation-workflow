---
name: nara-verify
description: 查核 NARA 檔案歸類、對照表或調卷資訊時使用。依原圖解密章、Catalog 與官方清冊核對 src/nara_classify.py 中的 RG、系列、Entry、Box、NAID，或用 lookup.py 查官方 JSONL。適用「查這份歸哪卷」「這個縮寫對嗎」，不執行入庫或改標籤。
---

# NARA 館藏歸類查核

## 什麼時候用

核對一份影像、整個資料夾或分類對照表時，分開回答兩個問題：**官方系列和控制號如何對應？手上的哪一份文件有證據屬於它？** 名詞與引用方式見[歸檔規範](../../../docs/nara歸檔規範.md)。只查證時維持唯讀，`src/nara_classify.py` 的主程式會寫庫。若另有回填需求，先核對[專案授權與備份規則](../../../AGENTS.md)。

## 步驟

1. **界定母體。** 區分程式登錄的代碼、`source/` 真實路徑與 Pilot 子集。查單件時從該件往父層讀，分列彼此衝突的線索。以下在 repo 根目錄執行，路徑只在本機檢視。
   ```sh
   rg -n "CTSF|UD 409" src/nara_classify.py
   python -X utf8 -c "from pathlib import Path;print([p.name for p in Path('source').rglob('*') if p.is_dir() and 'RG469CSF' in p.name])"
   ```
2. **先抄原證據。** 逐件看卷夾封面、撤件單、首頁與相鄰頁，記相對路徑或本地 UUID、箱標、原題、日期、收發單位、文號、Lot、解密章 NND。保留原字串、前導零及讀不清的字位。遇到 OCR 或手寫數字歧義，對照同件另一頁。查詢時只送必要的公開檔號、題名或機關名稱。
3. **查官方系列。** 在 [Catalog](https://catalog.archives.gov/) 限定 RG 與 Series，用題名片段、機關、Lot 或 NND 交叉搜尋。例：[RG 59 查 65D235](https://catalog.archives.gov/search?q=%2265D235%22&levelOfDescription=series&recordGroupNumber=59)。若網頁擷取只得到空殼，用能執行 JavaScript 的瀏覽器開紀錄。核對上層 RG、Level、Title、Other Title、Creator、Collected／Covers、Arrangement、控制號類型及 NAID。官方目錄的現行與舊 Entry 分列，連同後綴原樣保留。
4. **大量比對可改查官方匯出。** 從 [NARA 公開資料集](https://www.archives.gov/developer/national-archives-catalog-dataset) 選 `descriptions/record-groups/rg_469/` 等指定 RG。匿名清單例：[RG 469 分片](https://nara-national-archives-catalog.s3.amazonaws.com/?list-type=2&prefix=descriptions/record-groups/rg_469/)。先估大小，記來源、查閱日期、分片與缺漏。若 `IsTruncated` 為真，清單尚未列完。若有本地官方 JSONL 或保留 `record` 外層的系列摘錄，用[唯讀查詢工具](lookup.py)核對。下例路徑是本機暫存範例，換機可替換為實際輸入檔，無快取則走第 3 步。
   ```sh
   python -X utf8 .claude/skills/nara-verify/lookup.py tmp/nara-research-1220/469.jsonl --rg 469 --nnd 917807
   python -X utf8 .claude/skills/nara-verify/lookup.py tmp/nara-research-1220/84.jsonl --rg 84 --entry "UD 3257" --box 15
   ```
   `--nnd` 只查解密專案號，`--entry` 只查現行 HMS/MLR 條目號。逐筆檢查 `controls` 的 type 和 note。`--box` 列出含該箱號的行，包括舊箱號，沒有匹配行仍輸出系列。零命中只說明這批輸入未命中。
5. **下鑽至卷或件。** 從已核實的系列按 Search within this Series，使用原件英文題名、文號或關鍵詞。例：[在 2363845 查 Heads](https://catalog.archives.gov/search-within/2363845?q=Heads)。開啟結果，確認父系列、File Unit／Item、Container ID 和日期。沒有獨立卷件時，查系列的 Container List、Finding Aid 或館方清冊，記下可核實的最細層級。記錄清冊頁碼、舊箱與現箱對應。箱數、日期重疊或主題相似只能縮小範圍。
6. **逐筆比對再彙總。** 同一縮寫有衝突就按原件拆列。官方目錄、原始影像、程式推斷分欄；若只有候選，列出能區分它們的下一項證據。輸出時區分「文件原件日期」與「系列收集年代」，以及系列 NAID、卷 NAID、單件 NAID、數位物件與本地 UUID。

## 坑

- **2026-12-20｜同一縮寫跨系列。** 本地 CSF 樣本的 NND 978317、978318 指向 [P 377](https://catalog.archives.gov/id/3255128)，另一件 NND 978515 指向 [P 378](https://catalog.archives.gov/id/3386160)。用章號加機關和內容比對。NND 識別解密專案，不能單獨證明箱號或整夾歸屬。
- **2026-12-20｜同號異箱。** [RG 84 General Records](https://catalog.archives.gov/id/1756590) 的現箱 15 對應舊箱 5，舊箱 15 則對應現箱 25。保留完整箱單行再對年代。資料夾名尾端的年份也不宜併作箱號。
- **2026-12-20｜同名系列與異名。** [624490](https://catalog.archives.gov/id/624490) 和 [27499849](https://catalog.archives.gov/id/27499849) 同名。核對建立單位、Lot、子卷，保留原題中的拼法如 [Taipai](https://catalog.archives.gov/id/2291272)。不同系列下的縮寫、相同人名、同一份文件的副本都可能造成誤配。

## 做完怎麼確認

逐列回報：查閱日期、查核範圍／抽樣數、原件定位、原始證據、原對照、官方題名及層級、現行／舊 Entry、箱號、各層 NAID 與官方連結、判定、衝突與待補證據。未查到的欄位留空並說明。依[共用規則 12](../../../AGENTS.md)分別判定每個主張：證據吻合為「通過」，明確牴觸為「未達成」，證據不足為「未驗證」。附上具體查詢詞或可重跑的命令及資料範圍。

重現檢查：第一條 JSONL 查詢應能找回 [1742009](https://catalog.archives.gov/id/1742009) 的 UD 409，僅據此判定特定文件在 Box 231 仍為未驗證。RG 59 的 Heads 查詢可比對 [1960 年案卷 220915323](https://catalog.archives.gov/id/220915323) 與 Container 26。若官網資料已變，記錄差異與版本，勿為符合範例而覆寫證據。
