# Holocard versioned prices

2026-12-11：價格雲端自動更新尚未完成。

- 53 個卡號 watchlist；商品版本由遊々亭 slug/product ID 識別，資料解析、私人來源快照及歷史在 Supabase。
- GitHub Actions 使用短效 OIDC 工作身分，沒有 Supabase service role 或長期 job token 存在 GitHub。
- 首次雲端 run 48816513179 已驗證 job_start、來源回應入庫、job_finish；遊々亭在首卡售價搜尋回 HTTP403，後續請求停止，工作 failed。
- schedule 與 push 觸發已暫停，目前只留 workflow_dispatch。原因不明，不能當成已確認的反爬封鎖，不應反覆重試或繞過來源限制。
- 公開網站保留上次 107 個商品版本。不完整批次不覆蓋最新有效報價。
- 重新啟用排程前：取得允許且穩定的來源存取方式、驗證三個回歸卡號，再完成連續 3 次無人介入排程。
- 官方卡表／判例工作流程 holocard_assistant.yml 不受此暫停影響。

驗證紀錄：https://github.com/TELIFUJ/HOLOLIVE/actions/runs/48816513179
