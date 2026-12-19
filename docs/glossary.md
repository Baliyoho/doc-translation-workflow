# 名詞表 / Glossary — 這個詞在這裡是什麼意思

> 最後更新：2026-12-19（建立）

<!-- 檔頭開始 source: src/kit v2026-12-18.2 — 到下方的結束標記為止由範本管理；專案只改標記外，要改內容回範本改再同步 -->
> **本檔回答**：這個詞在這個專案裡是什麼意思、英文叫什麼。放什麼、怎麼寫、誰能改，見 [文件指南的 `docs/glossary.md` 一節](doc-guide.md#docsglossarymd)。
<!-- 檔頭結束 -->

## 共用名詞

<!-- 共用名詞開始 source: src/kit v2026-12-18.2 — 到下方的結束標記為止由範本管理；專案只改標記外，要改內容回範本改再同步 -->
- **交棒**（handoff）：session 把 repo 內的成果推上 origin，在交接文件留下現況及 repo 外成果的位置與狀態後，釋出工作中標記。
- **接棒**（pickup）：新的 session 從上一棒停下的地方接著做。
- **工作中標記**（advisory lock）：origin 上 `HANDOFF.md` 的「工作中」一行；`無（已交棒）` 表示沒人在做。大家約好遵守，不強制。
- **預設分支**（default branch）：測試要一直是過的那條分支，通常是 `main`。
- **工作分支**（feature branch）：`HANDOFF.md` 指定下一棒要接著做的分支。
- **常態入口**（always-loaded context）：每個 session 開場都會讀的文件，包括承載共用制度與專案規則的 `AGENTS.md`，以及 `HANDOFF.md`。
- **按需讀取的參考檔**（progressive disclosure）：只有遇到特定情況才讀的檔，例如 handoff skill、操作食譜。
- **文件指南**（documentation guide）：部署到每個專案的 `docs/doc-guide.md`，回答新內容該寫進哪份、每份文件怎麼寫；收「內容放哪」總表（寫入索引）與各文件的文件規定。
- **制度檢查**（system check）：每個專案都一樣的機械檢查，查結構、產生的區段、欄位、預算與祕密，不管內容對錯；部署後是 `tools/check_system.py`。
- **專案驗證**（project verification）：專案自己的檢查，查服務、測試或要人工確認的項目；部署後是 `tools/verify_state.py`，`HANDOFF.md` 的專案驗證指令預設指向它。
- **通過／未達成／未驗證**（pass / fail / unverified）：分別表示有證據符合條件、有證據不符合、或證據不足（含未跑與跳過）。回報見 [`AGENTS.md`](../AGENTS.md) 共用規則 12。
<!-- 共用名詞結束 -->

## 專案名詞

尚未定義專案專用名詞（待標準化流程設計定案後補入）。
