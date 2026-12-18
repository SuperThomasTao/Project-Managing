# rate-probe 结果（自动生成）

- 生成时间：2026-12-18 20:34:42
- 端点：https://ark.cn-beijing.volces.com/api/v3/chat/completions
- 模型：doubao-seed-2-1-lite-260915（thinking=disabled，max_tokens=32）
- 大输入：32000 字符；小输入：200 字符；重复：2 次
- 无预热大输入通过率：4/4

## 配额维度结论

双 Key 并发大输入 4/4 全部成功 → 配额表现为 **Key 级独立**，多 Key 可等效扩容（样本仍小，需加量复核）。

## 预热并发边界

- 全部成功的最大并发 lane 数：**4**
- 建议调度默认并行度：**4**（留一档余量取 3）

## 明细

| tag | key | chars | status | ms | err |
|---|---|---|---|---|---|
| warmup-lanes-1 | A(lite) | 50073 | 1/1 | 27918 |  |
| warmup-lanes-2 | A(lite) | 50073 | 2/2 | 20859 |  |
| warmup-lanes-3 | A(lite) | 50073 | 3/3 | 18084 |  |
| warmup-lanes-4 | A(lite) | 50073 | 4/4 | 21173 |  |
| seq-small | A(lite) | 200 | 200 | 1371 |  |
| seq-big-cold | A(lite) | 32000 | 200 | 815 |  |
| seq-small | A(lite) | 200 | 200 | 1629 |  |
| seq-big-cold | A(lite) | 32000 | 200 | 934 |  |
| seq2-big | A(lite) | 32000 | 200 | 788 |  |
| seq2-big | B(turbo) | 32000 | 200 | 1546 |  |
| par-big | A(lite) | 32000 | 200 | 2134 |  |
| par-big | B(turbo) | 32000 | 200 | 2199 |  |
| par-big | A(lite) | 32000 | 200 | 1105 |  |
| par-big | B(turbo) | 32000 | 200 | 1755 |  |

