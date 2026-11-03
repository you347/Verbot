# W3-A · Outputs 流式下载 + 记忆索引重建代理（Java）· 执行报告

- 任务编号：P3 收尾 Wave 3 · A 卡
- 角色：AG-JAVA-DL-MEM
- 执行时间：2026-10-31
- 仓库根：`c:\Users\Lenovo\Desktop\Verbot`
- 可写范围：`backend-java/src/main/java/com/verbot/output/**`、
  `backend-java/src/main/java/com/verbot/memory/**`、
  `backend-java/src/main/java/com/verbot/agent/client/**`、`backend-java/src/test/**`、
  `contracts/openapi/java-api.yaml`（仅 outputs 下载与 memories reindex 两段）
- 未改：`frontend/**`、`ai-python/**`、`contracts/openapi/python-internal.yaml`、
  `contracts/openapi/python-voice.yaml`、`database/**`

## 0. 结论

- `GET /api/v1/outputs/{output_id}/download` 已上线：快照优先、流式返回、中文文件名 RFC 5987、
  `nosniff` + `private, no-store`；文本与二进制真机下载通过。
- `POST /api/v1/memories/reindex` 已上线：按 100 条分批转发 Python，汇总
  `{total, indexed, skipped}`；0 条不调用 Python，Python 不可用返回 50001。
- 全量回归：**171 tests / 0 failures / 0 errors / 0 skipped**（基线 159，新增 12）。
- 真机 reindex 调用**暂缓**（依赖 C 卡 Python 端点）；已用“Python 未启动”验证失败路径不伪造成功。

## 1. 实际执行的完整命令清单

```powershell
# 1) 编译
cd backend-java
mvn.cmd -q -DskipTests compile

# 2) 定向测试
mvn.cmd -q '-Dtest=OutputServiceImplDownloadTest,OutputControllerDownloadTest,MemoryServiceImplReindexTest,MemoryControllerReindexTest' test

# 3) 全量测试（Java 服务未运行，避免覆盖 target/）
mvn.cmd -q test
# 聚合 → classes=27 tests=171 failures=0 errors=0 skipped=0

# 4) 环境恢复（本轮 Docker daemon 处于停止状态，先启动 Docker Desktop 再拉起容器/服务）
Start-Process 'C:\Users\Lenovo\AppData\Local\Programs\DockerDesktop\Docker Desktop.exe'
.\scripts\stack.ps1 start

# 5) 真机（demo JWT）
POST /auth/login {"method":"password","username":"demo","password":"VerbotDemo2026!"} → 200
GET  /outputs?page=1&size=20 → 4 条
GET  /outputs/9/download → 200 text/plain 53 bytes
GET  /outputs/5/download → 200 docx 548 bytes（临时夹具，见 §4.2）
GET  /outputs/999999/download → 404 40401
GET  /outputs/1/download（无 Token）→ 401 40101
POST /memories/reindex → 500 50001（Python 未启动，预期失败路径）
```

## 2. 改动清单

| 文件 | 改动 |
| --- | --- |
| `output/dto/response/OutputDownload.java` | **新增**：下载准备结果（path/fileName/contentType/size/fromSnapshot） |
| `output/service/OutputService.java` | 新增 `prepareDownload(outputId)` |
| `output/service/OutputServiceImpl.java` | 抽出共用 `resolveReadable()`（快照优先/绝对路径/常规文件），`readContent` 与下载共用；新增 MIME 映射表；`prepareDownload` 实现 |
| `output/controller/OutputController.java` | 新增 `GET /{output_id}/download`，`FileSystemResource` 流式 + 附件头 + 安全头 |
| `memory/dto/response/MemoryReindexData.java` | **新增**：`{total,indexed,skipped}` |
| `agent/client/dto/MemoryReindexPayload.java`、`MemoryReindexResult.java` | **新增**：内部请求/响应 DTO |
| `agent/client/PythonInternalClient.java`、`HttpPythonInternalClient.java` | 新增 `reindexMemories()`，复用 `postForBody` + `X-Internal-Key` |
| `memory/service/MemoryService(Impl).java` | 新增 `reindexGlobal()`：100 条分批、汇总计数、0 条短路 |
| `memory/controller/MemoryController.java` | 新增 `POST /api/v1/memories/reindex` |
| `contracts/openapi/java-api.yaml` | 新增 outputs download 路径（含响应头/二进制 schema）与 memories reindex 路径 + `MemoryReindexData` schema |
| 测试 | `OutputServiceImplDownloadTest`（7）、`OutputControllerDownloadTest`（1）、`MemoryServiceImplReindexTest`（3）、`MemoryControllerReindexTest`（1） |

## 3. 验收原始输出

### 3.1 定向测试

```
OutputServiceImplDownloadTest: tests=7 failures=0 errors=0
OutputControllerDownloadTest:  tests=1 failures=0 errors=0
MemoryServiceImplReindexTest:  tests=3 failures=0 errors=0
MemoryControllerReindexTest:   tests=1 failures=0 errors=0
```

### 3.2 全量回归

```
classes=27 tests=171 failures=0 errors=0 skipped=0   (MVN_EXIT=0)
```

### 3.3 真机下载

文本产出（id=9，NOTE.txt，53 bytes）：

```
download 200 ctype=text/plain len=53 db_size=53
disposition= attachment; filename="NOTE.txt"; filename*=UTF-8''NOTE.txt
nosniff=nosniff cache=private, no-store
```

二进制产出（id=5，docx）：

```
download 200 ctype=application/vnd.openxmlformats-officedocument.wordprocessingml.document
len=548
disposition= attachment; filename="____….docx"; filename*=UTF-8''%E8%BF%99…%E6%96%AD%E6%9C%BA%E5%88%B6.docx
nosniff=nosniff cache=private, no-store
head_bytes=b'PK\x03\x04BINA'
```

坏路径：

```
GET /outputs/999999/download（有 Token）→ 404 {"code":40401,"message":"产出文件不存在"}
GET /outputs/1/download（无 Token）    → 401 {"code":40101,"message":"未登录或 Token 失效"}
GET /outputs/5/download（夹具删除后）   → 404（磁盘文件丢失，与既有语义一致）
POST /memories/reindex（Python 未启动） → 500 {"code":50001,"message":"无法连接 Python 内部服务，请确认 Python 服务已启动"}
```

## 4. 设计偏差与说明

### 4.1 MIME 不用 MediaTypeFactory

首轮实现用 `MediaTypeFactory.getMediaType(fileName)`，单测发现 `.md` 被回落成
`application/octet-stream`。改为显式 `CONTENT_TYPES` 映射（常见文本/Office/图片/音视频），
未知类型仍回落 octet-stream。单测断言 `报告.md → text/markdown`。

### 4.2 二进制真机夹具

`outputs` 中唯一的 docx 记录（id=5）登记路径 `C:/tmp/长文件名.docx` 在磁盘上并不存在，
按设计应返回 404。为验证二进制流能力，临时创建该路径文件（548 bytes，`PK` 头），
验证后立即删除；未新增/修改数据库记录。该记录在验证后仍处于“登记路径缺失”状态
（属既有演示数据问题，不是本次回归）。

### 4.3 下载错误仍为 JSON

Controller 返回 `ResponseEntity<Resource>`；异常仍由 `GlobalExceptionHandler` 统一输出
`{code,message}` JSON，因此 404/401 与二进制 200 的响应类型不同，符合契约描述。

### 4.4 reindex 只做 Java 侧验证

C 卡的 Python `POST /api/v1/memories/reindex` 尚未合并，故未做真机成功路径；
Java 侧用单测覆盖 250 条 → 3 批、0 条短路、Python 异常上抛，
真机验证了失败路径返回 50001。合并后需补一次成功调用与向量条数核对。

## 5. 红线核对

- 未新增 `ResultCode`；错误码沿用 40001/40101/40401/50001。
- 二进制未包进 `ApiResponse`；未 `Files.readAllBytes` 到下载响应。
- 未改 memory 语义检索接口语义；未触碰 `python-internal.yaml`。
- 未改 `frontend/**`、`ai-python/**`、`database/**`。
- 契约只改 `java-api.yaml` 的 outputs 下载段与 memories reindex 段。

## 6. 后续（合并后）

1. 等 B 卡前端、C 卡 Python 合并，主 Agent 跑：
   - `POST /memories/reindex` 真机成功路径；核对 `memory_vectors` 中 `global_memory` 条数
     从 1 补到 3，再跑语义检索能看到历史两条。
2. 前端 B 卡改用 `/download` 后，验证中文文件名、二进制类型与 401 处理。——**已完成，见 §7**。
3. 若平台后续要支持断点续传，再评估 `Range` 请求；本卡未做，不在 P3 验收范围。

---

## 7. 合并后验证（主 Agent 执行）

A 卡代码与 B 卡前端改动同处 `master` 工作树（无跨分支 merge），运行中的 Java(:8082) 已加载新代码。用 `demo / VerbotDemo2026!` 实跑：

| 用例 | 数据 | 结果 |
|---|---|---|
| 文本下载 | id=9 `NOTE.txt` | 200 `text/plain` 53B；SHA256 `2EA691DF…A607FF` 与源文件一致 |
| docx 二进制 | id=5 中文长文件名 | 200 `application/vnd.openxmlformats-officedocument.wordprocessingml.document` 604B；SHA256 与源文件一致 |
| pdf 二进制 | id=10（`POST /callback/outputs` 新建） | 200 `application/pdf` 604B；SHA256 与源文件一致 |
| 磁盘丢失 | id=5 造夹具前 | 404 `40401 产出文件已不在磁盘上：C:/tmp/长文件名.docx` |
| 记录不存在 | id=999999 | 404 `40401 产出文件不存在` |
| 软删记录 | id=6（`is_deleted=1`） | 404 `40401 产出文件不存在` |
| 未登录 | 无 Authorization | 401 `40101 未登录或 Token 失效` |

中文文件名（RFC 5987）解码校验：`filename*=UTF-8''…` 解码结果与 DB `file_name` **完全相同**（`equal_db_file_name=True`）。

```text
Content-Disposition: attachment; filename="____________________________________________.docx"; filename*=UTF-8''%E8%BF%99%E6%98%AF…%E6%9C%BA%E5%88%B6.docx
X-Content-Type-Options: nosniff
Cache-Control: private, no-store
Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document
Content-Length: 604
```

字节一致性：docx 与 pdf 的下载文件 `Get-FileHash -Algorithm SHA256` 均与源文件一致（`MATCH=True`）。
`Content-Length` 取磁盘实际大小（id=5 登记 `file_size=204800`，磁盘 604 → 响应 604），符合设计。

预览链路无回归：`/outputs/9/content` 仍 200 JSON；`/outputs/10/content` 对 pdf 仍 400 `40001 该文件类型不支持文本预览：pdf`。

测试夹具说明：`C:/tmp/长文件名.docx` 与 `C:/tmp/report.pdf` 为验证用占位文件（604B），id=10 为 `verify-report.pdf` 验证记录，均留在 dev 环境便于复测。
