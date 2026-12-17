# Stage3 双模型自评审样例 - TASKS

---

- [x] T01 - 豆包 lite 生成交付物 + turbo 独立评审（双模型闭环）
  交付物：deliverable/review-note.md
  执行器：doubao-lite
  评审：doubao-turbo
  步骤：生成一份不超过 8 行的 Markdown：第一行是一级标题；包含一行原样标记 HARNESS-REVIEW-OK；一行注明由执行AI（worker）产出、经评审AI（reviewer）复审；一行用一句话说明双模型自评审是什么；不要多余内容。
  验收：findstr /C:"HARNESS-REVIEW-OK" deliverable\review-note.md

- [x] T02 - worktree 隔离任务：隔离区执行、验收通过后自动合并回主分支
  交付物：deliverable/isolated-note.md
  隔离：on
  执行器：doubao-lite
  步骤：生成一份不超过 5 行的 Markdown：第一行是一级标题；包含一行原样标记 HARNESS-ISOLATE-OK；一行说明本任务在隔离区（独立分支 + 独立 worktree）执行、通过验收后自动合并回主分支；不要多余内容。
  验收：findstr /C:"HARNESS-ISOLATE-OK" deliverable\isolated-note.md
