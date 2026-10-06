# demo-workspace — P1 演示与测试固件目录

本目录是 **P1 阶段演示 Agent「百炼助手」的工作区（沙箱白名单根）**，
也是 P1 安全用例（S1-S6）与 `file_read` 四种格式分支的真实测试固件。

## 为什么放在仓库里

依据 `doc/架构决策记录.md` v1.7 纠正项 C2 与 `doc/安全沙箱设计.md` §3.1：

- `~/Desktop`、`~/Documents`、`~/Downloads` **不进**全局白名单（禁止读取其他用户目录）。
- 让演示「帮我看看桌面上有哪些 PDF 文件」通过白名单的正确做法，是把演示 Agent 的
  `agent_configs.workspace_path` 指向一个**可演示目录**，而不是放宽白名单。
- 把该目录放在**仓库内**可让四名成员的环境完全一致、可复现、可进版本库，
  且不依赖任何个人机器的绝对路径。

## 目录内文件（均为无害占位内容，不含任何真实个人文件）

| 文件 | 用途 |
|---|---|
| `sample-report.pdf` | 极小的合法 PDF（1 页占位文字），覆盖 `file_read` 的 PDF 分支与 file_search 的 PDF 命中 |
| `sample-notes.txt` | 纯文本，覆盖 `file_read` 的 TXT 分支 |
| `sample-doc.docx` | Word 文档，覆盖 `file_read` 的 Word 分支 |
| `sample-data.xlsx` | Excel 工作簿，覆盖 `file_read` 的 Excel 分支 |
| `dummy.txt` | 供沙箱白名单 / 文件类型处理单测使用的普通文本固件 |

> 仓库内不放任何可执行体（`.exe` 等），文件类型黑名单由单元测试覆盖，不在本目录放样本。

## 与数据库的关系

`database/seed.sql` 中演示 Agent 的 `workspace_path` 写入的是一个**占位值**
（`C:/Users/Public/VerbotDemo`），因为 SQL 脚本无法得知各成员本机的仓库绝对路径。

导入 seed 后，请在本机执行一次：

```powershell
.\scripts\setup-demo.ps1
```

该脚本会把演示 Agent 的 `workspace_path` 改写为 **本机仓库内
`demo-workspace/` 的绝对路径**（正斜杠形态），使其通过沙箱 `must_exist` 校验，
同时仍不硬编码任何个人路径。