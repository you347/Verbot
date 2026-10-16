"""Verbot 沙箱（L2 Docker 隔离）

两层隔离架构的第二层 + 一个物理独立的联网沙箱：

| 容器 | 用途 | 网络 | 卷 |
|---|---|---|---|
| **执行沙箱**（``verbot-sandbox:py3.13-prebuilt``） | ``code_exec`` / ``shell_exec`` / 不可信 Skill | ``network_mode: none``（完全断网） | 工作区只读 + ``output/`` 可写 |
| **联网沙箱**（``verbot-sandbox:py3.13-net``） | ``web_scrape`` 渲染型分支（Playwright） | 允许出网（调用侧仅放行 80/443） | **不挂载任何宿主目录** |

依据
----
- ``doc/安全沙箱设计.md`` §二（两层隔离）/ §2.2（两容器必须物理隔离）/ §四（容器参数）
- ``doc/架构决策记录.md`` **D15**（P0/P1 禁用 exec，P2 上 Docker）/ **D27**（联网沙箱隔离）/ **D28**（预构建镜像）

入口
----
``sandbox.runner.get_sandbox_executor()`` —— 进程内单例执行器；
由 ``app/tools/exec_tools.py`` 调用，不直接被业务层引用。
"""
