package com.verbot.search.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.callback.entity.ConversationLog;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.ConversationLogMapper;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.search.dto.response.SearchConversationItem;
import com.verbot.search.dto.response.SearchData;
import com.verbot.search.dto.response.SearchOutputItem;
import com.verbot.search.dto.response.SearchSkillItem;
import com.verbot.search.dto.response.SearchTaskItem;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.stereotype.Service;

import java.util.List;

/**
 * 搜索服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>参数化查询：全部使用 MyBatis-Plus 的 {@code like}（底层为占位符参数），
 *       <b>禁止字符串拼接 SQL</b>；</li>
 *   <li>多用户隔离：产出 / 任务 / 对话查询强制带 {@code user_id}；Skill 为全局内置，不隔离；</li>
 *   <li>范围过滤：{@code type=all} 查四类；指定单类时其余类别返回空数组（不返回 null）；</li>
 *   <li>分页语义：{@code page/size} 作用于每一类的条数上限（{@code LIMIT size OFFSET (page-1)*size}）。</li>
 * </ul>
 */
@Service
public class SearchServiceImpl implements SearchService {

    private static final String TYPE_ALL = "all";

    private static final String TYPE_OUTPUTS = "outputs";

    private static final String TYPE_TASKS = "tasks";

    private static final String TYPE_CONVERSATIONS = "conversations";

    private static final String TYPE_SKILLS = "skills";

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 50;

    private final OutputMapper outputMapper;

    private final TaskMapper taskMapper;

    private final ConversationLogMapper conversationLogMapper;

    private final SkillMapper skillMapper;

    public SearchServiceImpl(OutputMapper outputMapper,
                             TaskMapper taskMapper,
                             ConversationLogMapper conversationLogMapper,
                             SkillMapper skillMapper) {
        this.outputMapper = outputMapper;
        this.taskMapper = taskMapper;
        this.conversationLogMapper = conversationLogMapper;
        this.skillMapper = skillMapper;
    }

    @Override
    public SearchData search(String keyword, String type, int page, int size) {
        long userId = requireLoginUserId();
        if (keyword == null || keyword.isBlank()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "搜索关键词不能为空");
        }
        String scope = (type == null || type.isBlank()) ? TYPE_ALL : type.trim();
        int p = page < 1 ? 1 : page;
        int s = size < 1 ? DEFAULT_PAGE_SIZE : Math.min(size, MAX_PAGE_SIZE);
        String limitSql = "LIMIT " + s + " OFFSET " + (long) (p - 1) * s;
        String like = keyword.trim();

        List<SearchOutputItem> outputs = wants(scope, TYPE_OUTPUTS)
                ? searchOutputs(userId, like, limitSql) : List.of();
        List<SearchTaskItem> tasks = wants(scope, TYPE_TASKS)
                ? searchTasks(userId, like, limitSql) : List.of();
        List<SearchConversationItem> conversations = wants(scope, TYPE_CONVERSATIONS)
                ? searchConversations(userId, like, limitSql) : List.of();
        List<SearchSkillItem> skills = wants(scope, TYPE_SKILLS)
                ? searchSkills(like, limitSql) : List.of();

        return new SearchData(outputs, tasks, conversations, skills);
    }

    // ---------------------------------------------------------------------
    // 各类目查询
    // ---------------------------------------------------------------------

    private List<SearchOutputItem> searchOutputs(long userId, String like, String limitSql) {
        return outputMapper.selectList(Wrappers.<Output>lambdaQuery()
                        .eq(Output::getUserId, userId)
                        .eq(Output::getIsDeleted, false)
                        .like(Output::getFileName, like)
                        .orderByDesc(Output::getCreatedAt)
                        .last(limitSql))
                .stream().map(o -> {
                    SearchOutputItem item = new SearchOutputItem();
                    item.setId(o.getId());
                    item.setFileName(o.getFileName());
                    item.setFileType(o.getFileType());
                    item.setCreatedAt(o.getCreatedAt());
                    return item;
                }).toList();
    }

    private List<SearchTaskItem> searchTasks(long userId, String like, String limitSql) {
        return taskMapper.selectList(Wrappers.<Task>lambdaQuery()
                        .eq(Task::getUserId, userId)
                        .like(Task::getTitle, like)
                        .orderByDesc(Task::getCreatedAt)
                        .last(limitSql))
                .stream().map(t -> {
                    SearchTaskItem item = new SearchTaskItem();
                    item.setId(t.getId());
                    item.setTitle(t.getTitle());
                    item.setStatus(t.getStatus());
                    item.setCreatedAt(t.getCreatedAt());
                    return item;
                }).toList();
    }

    private List<SearchConversationItem> searchConversations(long userId, String like, String limitSql) {
        return conversationLogMapper.selectList(Wrappers.<ConversationLog>lambdaQuery()
                        .eq(ConversationLog::getUserId, userId)
                        .like(ConversationLog::getContent, like)
                        .orderByDesc(ConversationLog::getCreatedAt)
                        .last(limitSql))
                .stream().map(c -> {
                    SearchConversationItem item = new SearchConversationItem();
                    item.setId(c.getId());
                    item.setRole(c.getRole());
                    item.setContent(c.getContent());
                    item.setCreatedAt(c.getCreatedAt());
                    return item;
                }).toList();
    }

    private List<SearchSkillItem> searchSkills(String like, String limitSql) {
        return skillMapper.selectList(Wrappers.<Skill>lambdaQuery()
                        .like(Skill::getName, like)
                        .orderByAsc(Skill::getId)
                        .last(limitSql))
                .stream().map(s -> {
                    SearchSkillItem item = new SearchSkillItem();
                    item.setId(s.getId());
                    item.setSkillCode(s.getSkillCode());
                    item.setName(s.getName());
                    item.setDescription(s.getDescription());
                    return item;
                }).toList();
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    private boolean wants(String scope, String category) {
        return TYPE_ALL.equalsIgnoreCase(scope) || category.equalsIgnoreCase(scope);
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}
