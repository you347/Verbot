package com.verbot.agent.dto.response;

import java.util.Map;

/**
 * Agent 草稿的输入/输出 JSON Schema，对应 {@code java-api.yaml#AgentDraftIOSchema}。
 *
 * <p>两者均为 JSON Schema 对象（可空）；刻意不做强类型化，以 {@code Map} 承接。</p>
 */
public class AgentDraftIOSchema {

    private Map<String, Object> input;

    private Map<String, Object> output;

    public Map<String, Object> getInput() {
        return input;
    }

    public void setInput(Map<String, Object> input) {
        this.input = input;
    }

    public Map<String, Object> getOutput() {
        return output;
    }

    public void setOutput(Map<String, Object> output) {
        this.output = output;
    }
}