# API 健康与 DSH 恢复记录（2026-12-20）

状态：DSH 已恢复并由用户确认可用。

## 已执行

- 备份当前 DSH profile：`Super Agent/dsh/backup/cordis.patch.yml.20261220-050413.before-recovery.bak`
- 恢复 `llm-deepseek.config.models` 模型清单，保留 subagent 模型选择与默认模型配置。
- 增加桥启动辅助与恢复脚本：`Super Agent/dsh/start-bridge-hidden.ps1`、`Super Agent/dsh/recover-dsh.ps1`。
- 用户在 DSH Desktop 侧确认修复完成、对话可用。

## 验证结论

- DSH：可用（用户侧实测）。
- 协议桥：随 DSH 恢复可用。
