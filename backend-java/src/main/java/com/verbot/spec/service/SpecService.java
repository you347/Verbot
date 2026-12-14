package com.verbot.spec.service;

import com.verbot.spec.dto.SpecCreateRequest;
import com.verbot.spec.dto.SpecDocumentItem;
import com.verbot.spec.dto.SpecUpdateRequest;

import java.util.List;

/** 规格文档服务：当前用户的 CRUD。 */
public interface SpecService {

    /** 当前用户的规格文档（按更新时间倒序）。 */
    List<SpecDocumentItem> list();

    SpecDocumentItem create(SpecCreateRequest request);

    SpecDocumentItem get(long id);

    SpecDocumentItem update(long id, SpecUpdateRequest request);

    void delete(long id);
}
