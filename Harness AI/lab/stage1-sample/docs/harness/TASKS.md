# Stage1 隔离样例 - TASKS

---

- [x] T01 - 执行器创建 notes.txt（成功路径）
  目标文件：notes.txt
  步骤：在项目根目录创建 `notes.txt`，内容为一行：`HARNESS-VERIFY-OK`
  验收：findstr /C:"HARNESS-VERIFY-OK" notes.txt

- [ ] T02 - 失败打回演示
  目标文件：bad.txt
  交付物：bad.txt
  步骤：在项目根目录创建 `bad.txt`，内容为一行：`FAIL-MARK`
  验收：findstr /C:"HARNESS-VERIFY-OK" bad.txt
