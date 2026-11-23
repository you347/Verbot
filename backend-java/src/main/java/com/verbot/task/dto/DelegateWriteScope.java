package com.verbot.task.dto;

import java.util.List;

/**
 * delegate 写作用域引用（WB-11 / D6 additive），对应
 * {@code java-api.yaml#DelegateWriteScope}。
 *
 * <p>由 Python 父 Agent 在 delegate 请求中声明；Java 只做形态/枚举校验并回显，
 * <b>不执行 git、不落库、不做跨进程租约</b>（跨进程租约表是条件性 L1，不在 WB-11
 * 范围）。实际 unique-writer 冲突拒绝由 Python 进程内 registry 执行。</p>
 *
 * <p>形态：{@code {mode: "files", paths: ["src/", "docs/x.md"]}} 或
 * {@code {mode: "workspace"}}（整个工作区）。mode 缺省视为 {@code files}。</p>
 */
public class DelegateWriteScope {

    /** files=声明具体路径；workspace=整个工作区。 */
    private String mode;

    /** 相对父工作区的路径/glob；mode=workspace 时必须为空。 */
    private List<String> paths;

    public DelegateWriteScope() {
    }

    public DelegateWriteScope(String mode, List<String> paths) {
        this.mode = mode;
        this.paths = paths;
    }

    public String getMode() {
        return mode;
    }

    public void setMode(String mode) {
        this.mode = mode;
    }

    public List<String> getPaths() {
        return paths;
    }

    public void setPaths(List<String> paths) {
        this.paths = paths;
    }
}