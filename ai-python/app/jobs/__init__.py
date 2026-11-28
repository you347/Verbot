"""后台 Job 包（Harness Phase 1）。

本包只承载**执行面数据**相关能力：共享 spool 路径/游标工具（``app.jobs.spool``）。
Job Manager、Java internal client 等控制面能力由 H3A-P2 在本包内新增。
"""