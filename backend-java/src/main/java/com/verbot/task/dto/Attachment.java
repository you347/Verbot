package com.verbot.task.dto;

/**
 * 任务附件对象，对应 {@code java-api.yaml#Attachment}。
 *
 * <p>type=file 时携带 path；type=skill / output 时携带 id。</p>
 */
public class Attachment {

    private String type;

    private String path;

    private Long id;

    public String getType() {
        return type;
    }

    public void setType(String type) {
        this.type = type;
    }

    public String getPath() {
        return path;
    }

    public void setPath(String path) {
        this.path = path;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }
}