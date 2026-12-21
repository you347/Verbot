package com.verbot.project.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.project.dto.ProjectFolder;
import com.verbot.project.dto.request.ProjectCreateRequest;
import com.verbot.project.dto.request.ProjectUpdateRequest;
import com.verbot.project.dto.response.ProjectItem;
import com.verbot.project.entity.Project;
import com.verbot.project.mapper.ProjectMapper;
import com.verbot.session.entity.Session;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.workspace.service.WorkspacePathResolver;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * LA-13 分组多文件夹单元测试（ProjectServiceImpl）。
 */
@ExtendWith(MockitoExtension.class)
class ProjectFoldersTest {

    private static final long USER_ID = 7L;
    private static final long PROJECT_ID = 5L;

    @Mock private ProjectMapper projectMapper;
    @Mock private SessionMapper sessionMapper;
    @Mock private WorkspacePathResolver workspacePathResolver;
    @Mock private TaskMapper taskMapper;
    @Mock private JdbcTemplate jdbcTemplate;

    private ProjectServiceImpl service;
    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Project.class);
        TableInfoHelper.initTableInfo(assistant, Session.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    @BeforeEach
    void setUp() {
        service = new ProjectServiceImpl(projectMapper, sessionMapper, workspacePathResolver,
                taskMapper, jdbcTemplate);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        lenient().when(StpUtil.getLoginIdAsLong()).thenReturn(USER_ID);
        lenient().when(workspacePathResolver.resolve(anyString())).thenAnswer(inv -> {
            String input = inv.getArgument(0);
            String normalized = input.replace("/host/", "/workspaces/");
            return new WorkspacePathResolver.Resolved(input, normalized, normalized, input, false);
        });
        lenient().when(projectMapper.selectCount(any())).thenReturn(0L);
        lenient().when(sessionMapper.update(isNull(), any())).thenReturn(1);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private static Project project(String workspacePath, String folders, int foldersVersion) {
        Project project = new Project();
        project.setId(PROJECT_ID);
        project.setUserId(USER_ID);
        project.setName("周报项目");
        project.setWorkspacePath(workspacePath);
        project.setFolders(folders);
        project.setFoldersVersion(foldersVersion);
        project.setPinned(0);
        project.setArchived(0);
        project.setIsInbox(0);
        project.setCreatedAt(LocalDateTime.of(2026, 12, 20, 9, 0));
        project.setUpdatedAt(LocalDateTime.of(2026, 12, 20, 9, 0));
        return project;
    }

    private static ProjectFolder folder(String path, boolean primary) {
        return new ProjectFolder(path, primary);
    }

    // ------------------------------------------------------------------
    // 创建 & 规范化
    // ------------------------------------------------------------------

    @Test
    @DisplayName("创建：folders 主文件夹镜像 workspace_path，保留次级文件夹并写 JSON")
    void create_withFoldersMirrorsPrimary() {
        ProjectCreateRequest request = new ProjectCreateRequest();
        request.setName("多目录项目");
        request.setWorkspacePath("/host/a");
        request.setFolders(List.of(folder("/host/a", true), folder("/host/b", false)));
        doAnswer(invocation -> {
            Project inserted = invocation.getArgument(0);
            inserted.setId(10L);
            return 1;
        }).when(projectMapper).insert(any(Project.class));

        ProjectItem item = service.create(request);

        assertEquals(10L, item.getId());
        ArgumentCaptor<Project> captor = ArgumentCaptor.forClass(Project.class);
        verify(projectMapper).insert(captor.capture());
        Project saved = captor.getValue();
        assertEquals("/workspaces/a", saved.getWorkspacePath());
        assertTrue(saved.getFolders().contains("\"/workspaces/a\""));
        assertTrue(saved.getFolders().contains("\"/workspaces/b\""));
        assertTrue(saved.getFolders().contains("\"primary\":true"));
        assertEquals(0, saved.getFoldersVersion());
        assertEquals(2, item.getFolders().size());
    }

    @Test
    @DisplayName("规范化拒绝：无主文件夹 / 多个主文件夹 / 重复路径 / 空集合 / 超过上限")
    void normalizeFolders_rejectsInvalidSets() {
        // 无主文件夹
        BusinessException noPrimary = assertThrows(BusinessException.class,
                () -> service.normalizeFolders(List.of(folder("/host/a", false)), null));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), noPrimary.getCode());
        // 多个主文件夹
        assertThrows(BusinessException.class, () -> service.normalizeFolders(
                List.of(folder("/host/a", true), folder("/host/b", true)), null));
        // 重复路径（主+从同路径）
        BusinessException dup = assertThrows(BusinessException.class,
                () -> service.normalizeFolders(
                        List.of(folder("/host/a", true), folder("/host/a", false)), null));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), dup.getCode());
        // 空集合
        assertThrows(BusinessException.class, () -> service.normalizeFolders(List.of(), null));
        // 超过 8 个
        List<ProjectFolder> tooMany = new java.util.ArrayList<>();
        tooMany.add(folder("/host/a", true));
        for (int i = 1; i < 9; i++) {
            tooMany.add(folder("/host/x" + i, false));
        }
        assertThrows(BusinessException.class, () -> service.normalizeFolders(tooMany, null));
    }

    @Test
    @DisplayName("旧项目 folders=NULL 读取兼容为 [{workspace_path, primary:true}]，secondaryFolders 为空")
    void legacyProject_fallsBackToSinglePrimary() {
        Project legacy = project("/workspaces/legacy", null, 0);
        ProjectItem item = service.toItem(legacy, 0, null);
        assertEquals(1, item.getFolders().size());
        assertEquals("/workspaces/legacy", item.getFolders().get(0).getPath());
        assertTrue(item.getFolders().get(0).isPrimary());
        assertEquals(0, item.getFoldersVersion());
        assertTrue(service.secondaryFolders(legacy).isEmpty());
    }

    // ------------------------------------------------------------------
    // 更新：apply_to / active_sessions / 审计
    // ------------------------------------------------------------------

    @Test
    @DisplayName("更新 folders 变化但缺 apply_to → 40001，不写库")
    void update_foldersChangedRequiresApplyTo() {
        when(projectMapper.selectOne(any())).thenReturn(project("/workspaces/a", null, 0));
        ProjectUpdateRequest request = new ProjectUpdateRequest();
        request.setFolders(List.of(folder("/host/a", true), folder("/host/b", false)));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(PROJECT_ID, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(projectMapper, never()).update(isNull(), any());
        verify(jdbcTemplate, never()).update(anyString(), any(), any());
    }

    @Test
    @DisplayName("更新 folders 空集合 → 40001（集合非空约束）")
    void update_emptyFoldersRejected() {
        when(projectMapper.selectOne(any())).thenReturn(project("/workspaces/a", null, 0));
        ProjectUpdateRequest request = new ProjectUpdateRequest();
        request.setFolders(List.of());
        request.setApplyTo("new_sessions_only");
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(PROJECT_ID, request));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("更新 apply_to=new_sessions_only：只改项目 folders/version/主路径并写审计，不迁移会话")
    @SuppressWarnings("unchecked")
    void update_newSessionsOnly_updatesProjectAndAudits() {
        Project before = project("/workspaces/a", null, 2);
        Project after = project("/workspaces/b", "[{\"path\":\"/workspaces/b\",\"primary\":true},"
                + "{\"path\":\"/workspaces/c\",\"primary\":false}]", 3);
        when(projectMapper.selectOne(any())).thenReturn(before, after);
        when(projectMapper.update(isNull(), any())).thenReturn(1);
        when(sessionMapper.selectCount(any())).thenReturn(0L);

        ProjectUpdateRequest request = new ProjectUpdateRequest();
        request.setFolders(List.of(folder("/host/b", true), folder("/host/c", false)));
        request.setApplyTo("new_sessions_only");

        ProjectItem item = service.update(PROJECT_ID, request);

        assertEquals("/workspaces/b", item.getWorkspacePath());
        assertEquals(3, item.getFoldersVersion());
        ArgumentCaptor<Wrapper<Project>> wrapperCaptor = ArgumentCaptor.forClass(Wrapper.class);
        verify(projectMapper).update(isNull(), wrapperCaptor.capture());
        LambdaUpdateWrapper<Project> wrapper = (LambdaUpdateWrapper<Project>) wrapperCaptor.getValue();
        assertTrue(wrapper.getSqlSet().contains("folders"));
        assertTrue(wrapper.getSqlSet().contains("workspace_path"));
        assertTrue(wrapper.getSqlSet().contains("folders_version"));
        assertTrue(wrapper.getParamNameValuePairs().containsValue(3));
        assertTrue(wrapper.getParamNameValuePairs().containsValue("/workspaces/b"));

        verify(sessionMapper, never()).update(isNull(), any());
        verify(taskMapper, never()).selectOne(any());
        ArgumentCaptor<String> sqlCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<Object> msgCaptor = ArgumentCaptor.forClass(Object.class);
        ArgumentCaptor<Object> userCaptor = ArgumentCaptor.forClass(Object.class);
        verify(jdbcTemplate).update(sqlCaptor.capture(), userCaptor.capture(), msgCaptor.capture());
        String message = String.valueOf(msgCaptor.getValue());
        assertTrue(message.contains("project_id=" + PROJECT_ID));
        assertTrue(message.contains("operator_user_id=" + USER_ID));
        assertTrue(message.contains("folders_version_before=2"));
        assertTrue(message.contains("folders_version_after=3"));
        assertTrue(message.contains("apply_to=new_sessions_only"));
    }

    @Test
    @DisplayName("更新 apply_to=active_sessions：仅迁移最新任务状态属于进行中的会话，写入主/附加路径")
    @SuppressWarnings("unchecked")
    void update_activeSessions_migratesOnlyInProgressSessions() {
        Project before = project("/workspaces/a", null, 0);
        Project after = project("/workspaces/b", "[{\"path\":\"/workspaces/b\",\"primary\":true},"
                + "{\"path\":\"/workspaces/c\",\"primary\":false}]", 1);
        when(projectMapper.selectOne(any())).thenReturn(before, after);
        when(projectMapper.update(isNull(), any())).thenReturn(1);
        when(sessionMapper.selectCount(any())).thenReturn(2L);

        Session active = new Session();
        active.setSessionId("s-active");
        active.setUserId(USER_ID);
        active.setProjectId(PROJECT_ID);
        active.setWorkspacePath("/workspaces/a");
        Session idle = new Session();
        idle.setSessionId("s-idle");
        idle.setUserId(USER_ID);
        idle.setProjectId(PROJECT_ID);
        idle.setWorkspacePath("/workspaces/a");
        when(sessionMapper.selectList(any())).thenReturn(List.of(active, idle));

        Task executing = new Task();
        executing.setId(101L);
        executing.setStatus("executing");
        Task done = new Task();
        done.setId(102L);
        done.setStatus("done");
        when(taskMapper.selectOne(any())).thenReturn(executing, done);

        ProjectUpdateRequest request = new ProjectUpdateRequest();
        request.setFolders(List.of(folder("/host/b", true), folder("/host/c", false)));
        request.setApplyTo("active_sessions");
        service.update(PROJECT_ID, request);

        ArgumentCaptor<Wrapper<Session>> sessionCaptor = ArgumentCaptor.forClass(Wrapper.class);
        verify(sessionMapper, times(1)).update(isNull(), sessionCaptor.capture());
        LambdaUpdateWrapper<Session> wrapper = (LambdaUpdateWrapper<Session>) sessionCaptor.getValue();
        assertTrue(wrapper.getSqlSet().contains("workspace_path"));
        assertTrue(wrapper.getSqlSet().contains("extra_workspace_paths"));
        assertTrue(wrapper.getParamNameValuePairs().containsValue("/workspaces/b"));
        assertTrue(wrapper.getParamNameValuePairs().containsValue("[\"/workspaces/c\"]"));
        assertTrue(wrapper.getSqlSegment().contains("session_id"));
        assertTrue(wrapper.getSqlSegment().contains("user_id"));
    }

    @Test
    @DisplayName("apply_to 非法值 → 40001；folders 未变化时不要求 apply_to 且不 bump version")
    @SuppressWarnings("unchecked")
    void update_unchangedFoldersDoesNotRequireApplyTo() {
        Project before = project("/workspaces/a", null, 0);
        when(projectMapper.selectOne(any())).thenReturn(before, before);
        when(projectMapper.update(isNull(), any())).thenReturn(1);
        when(sessionMapper.selectCount(any())).thenReturn(0L);

        ProjectUpdateRequest same = new ProjectUpdateRequest();
        same.setFolders(List.of(folder("/host/a", true)));
        service.update(PROJECT_ID, same);

        ArgumentCaptor<Wrapper<Project>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(projectMapper).update(isNull(), captor.capture());
        LambdaUpdateWrapper<Project> wrapper = (LambdaUpdateWrapper<Project>) captor.getValue();
        assertFalse(wrapper.getSqlSet().contains("folders_version"));
        verify(jdbcTemplate, never()).update(anyString(), any(), any());

        Mockito.reset(projectMapper);
        when(projectMapper.selectOne(any())).thenReturn(before);
        ProjectUpdateRequest bad = new ProjectUpdateRequest();
        bad.setFolders(List.of(folder("/host/b", true)));
        bad.setApplyTo("everything");
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(PROJECT_ID, bad));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("secondaryFolders 只返回非主文件夹路径")
    void secondaryFolders_excludesPrimary() {
        Project project = project("/workspaces/a",
                "[{\"path\":\"/workspaces/a\",\"primary\":true},{\"path\":\"/workspaces/b\",\"primary\":false},"
                        + "{\"path\":\"/workspaces/c\",\"primary\":false}]", 1);
        assertEquals(List.of("/workspaces/b", "/workspaces/c"), service.secondaryFolders(project));
        assertNotNull(project.getFolders());
    }
}
