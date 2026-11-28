# R-02 HashParity 报告（Java 校验小卡）

> 卡：R-02 跨语言 hash 校验（只加 JUnit 测试，不改生产代码）
> 基线：master `79575f4` + 共享工作树（他卡未提交改动不回滚）
> 状态：**一致（PASS）**；未 commit/push；未重启服务；未对 3307 执行迁移；未改生产 Java/Python/contracts/DB/frontend。

## 0. 结论

Java `PlanHashSupport.canonicalSteps` + `hashPlan(new ObjectMapper())` 对给定 steps 产出的
canonical JSON 与 Python **逐字节一致**，SHA-256 完全相同 → 满足 `contracts/ws/events.md` §5.5 唯一口径。

| 项 | 值 |
|---|---|
| Java hash | `c6e6e5b369a909ae5dbfbb2da87ba997789687a79e97371adbc2449b193c07f2` |
| Python hash | `c6e6e5b369a909ae5dbfbb2da87ba997789687a79e97371adbc2449b193c07f2` |
| 是否一致 | **是** |

## 1. Java 序列化 JSON 原文

```json
[{"order":1,"description":"汇总要点","tool":"none"},{"order":2,"description":"读取 报告.pdf","tool":"file_read"},{"order":3,"description":"搜索 Desktop 目录下的 PDF","tool":"none"}]
```

键序 order/description/tool、无多余空白、非 ASCII 未转义（UTF-8 直出），与 Python
`json.dumps(..., ensure_ascii=False, separators=(',',':'))` 同形。
（控制台为 GBK 会显示乱码，仅为终端编码问题，字节序列一致——hash 相同即证。）

## 2. 断言覆盖（新增 `PlanHashSupportVectorTest`，3 条）

1. `canonicalSteps` 结果 = Python canonical，order/description/tool **逐字段**断言
   （覆盖：order 乱序重排 1..N、description 首尾空白 trim、tool `" none "` trim、tool 缺省/空串 → `none`）。
2. `hashPlan(canonical, objectMapper)` = `c6e6...c07f2`，并断言等于 `sha256Hex(同一份序列化 JSON)`（同源）。
3. 纯 ASCII 向量 `[{"order":1,"description":"read file","tool":"file_read"}]`：只断言序列化形态、
   两次调用稳定、长度 64、`[0-9a-f]{64}`，**不硬编码未知 hash**。

## 3. 测试输出

```
[R-02 vector] java json  = [{"order":1,"description":"汇总要点","tool":"none"}, ...]
[R-02 vector] java hash  = c6e6e5b369a909ae5dbfbb2da87ba997789687a79e97371adbc2449b193c07f2
[R-02 vector] python hash= c6e6e5b369a909ae5dbfbb2da87ba997789687a79e97371adbc2449b193c07f2
Tests run: 3, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.task.service.PlanHashSupportVectorTest
BUILD SUCCESS
```

命令：`mvn -q -f backend-java/pom.xml -Dtest=PlanHashSupportVectorTest test`（JDK 21 / Maven 3.9.16）。

## 4. 遗留与口径提醒

- 测试用裸 `new ObjectMapper()`（Jackson 3 `tools.jackson.databind`），未设 `SNAKE_CASE`；本向量字段均为单词，
  与 Spring 全局 `property-naming-strategy: SNAKE_CASE` 序列化结果等价。若未来 `TaskPlanStep` 出现多词字段，
  本向量需同步复查命名策略。
- `ToolResultEventMapper` 等无关链路未触碰；本次零生产改动。