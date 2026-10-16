package com.verbot.task.dto;

/**
 * 步骤标签对象，对应 {@code java-api.yaml#StepTag}。
 *
 * <p>用于思考链可视化（文件/来源 pill，P2.7 引入），对齐
 * {@code thinking-chain-spec.md} §4.2 / §12.2。</p>
 */
public class StepTag {

    private String icon;

    private String label;

    private String color;

    public String getIcon() {
        return icon;
    }

    public void setIcon(String icon) {
        this.icon = icon;
    }

    public String getLabel() {
        return label;
    }

    public void setLabel(String label) {
        this.label = label;
    }

    public String getColor() {
        return color;
    }

    public void setColor(String color) {
        this.color = color;
    }
}