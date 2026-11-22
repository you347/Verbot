# WB-2a 报告 · 沙箱镜像构建与 exec 真执行验收

- 卡：`ag/cards/WB-2-RUNTIME-CLOSE.md` §2；裁决：W-D4「批准构建（2026-11-22）」。
- 范围：只构建 `sandbox-exec` 镜像并做隔离自检 / 真后端 exec 验收；未改 runner、未改隔离参数、未接 AG-5。
- 状态：**通过**（镜像可用；exec allow 路径真实执行；完成闸仍按 exec:unverified 阻断）。

## 1. 构建

```powershell
docker compose -f ai-python/sandbox/docker-compose.yml build `
  --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple sandbox-exec
```

- 镜像：`verbot-sandbox:py3.13-prebuilt`（EXEC_IMAGE 与此一致）
- Image ID：`sha256:16e7b9e74edcf50d29385c73ec46d6d81ecc12b15cd5f035a528ddb2a879f82c`
- 大小：288MB；基础镜像 `python:3.13-slim-bookworm`；固定依赖 numpy 2.1.3 / pandas 2.2.3 / openpyxl 3.1.5 / python-docx 1.1.2 / requests 2.32.3
- 构建退出码：0（日志 `.run/logs/sandbox-build.log`，本机 gitignored）
- 说明：构建期用清华 PyPI 镜像加速；只影响构建期下载，不改镜像内容语义。

## 2. 隔离自检（按 runner 同参数）

```text
docker run --rm --network=none --read-only --memory=256m --cpus=0.5 \
  --user=1000:1000 --tmpfs /tmp:rw,size=64m \
  -v <demo-workspace>:/workspace:ro -v <output>:/output:rw verbot-sandbox:py3.13-prebuilt ...
```

| 检查 | 结果 |
|---|---|
| uid | `1000`（非 root） |
| 依赖导入 | numpy 2.1.3 / pandas 2.2.3 可导入 |
| 工作区 | `/workspace` 只读（`os.access(W_OK)=False`），可列出文件 |
| 产出目录 | `/output` 可写（shell 写入 `sandbox-ok` 成功，取证后已删除） |
| 网络 | `--network=none` 下 `socket.create_connection(('1.1.1.1',80))` → `OSError: [Errno 101] Network is unreachable`（退出码 1） |
| shell | `sh -c` 正常执行 |

## 3. 真后端 exec 验收（allow_once）

| 步骤 | 值 |
|---|---|
| 提交 | 会话消息（agent 1, goal, workspace=demo-workspace） |
| task_id | **10714171306** |
| 权限请求/回执 | `tool_permission_request` → API `allow_once`（request `df91d69ba417`，HTTP 200） |
| step | `shell_exec` status=`error`，output=「**沙箱执行完成**；写后校验未通过（写/外部工具未注册只读探针（默认不判完成））」 |
| 任务收口 | `status=error`，result_summary「⚠️ 存在未闭环的写后校验：shell_exec:unverified」 |
| 通知 | `notifications` 无 task_done（0 行） |

对照（构建前）：task `10714171305` 同一路径 step output「沙箱执行失败（退出码 125）」→ 镜像缺失；构建后变为「沙箱执行完成」，证明 **exec 真执行**。

## 4. 结论与未闭合

- **V-1 通过**：镜像可构建、隔离参数有效、exec allow 路径真实执行；完成闸仍按 `unverified` 阻断，未因“执行成功”误判 done。
- **未闭合（如实）**：`tool_result_events` 未记录 task 306 的 exec 结果（该步骤被校验降级为 error，未走产出账本），命令 stdout 未存档；当前证据为 step 输出与任务收口字段。
- WB-2b（AG-5 运行时）未开始，仍等 G-A3 并行线提交后开工；本轮未重启服务（沙箱镜像由 runner 每次执行时读取，无需重启）。
- 本报告不宣称 exec “成功完成业务目标”——按当前口径 exec 一律 unverified，故任务必须 error。