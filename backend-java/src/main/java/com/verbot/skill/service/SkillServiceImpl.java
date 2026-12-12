package com.verbot.skill.service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.agent.entity.AgentWorkflowSkill;
import com.verbot.agent.entity.WorkflowSkill;
import com.verbot.agent.mapper.AgentWorkflowSkillMapper;
import com.verbot.agent.mapper.WorkflowSkillMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.skill.dto.response.SkillDetail;
import com.verbot.skill.dto.response.SkillListItem;

import tools.jackson.databind.ObjectMapper;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;
import org.springframework.web.multipart.MultipartFile;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;

/**
 * 工作流技能目录实现（数据源 {@code skills}）。
 *
 * <p>2026-12-12 起支持用户上传技能：</p>
 * <ul>
 *   <li>接受 {@code .md} / {@code .skill}（SKILL.md 文本）或 {@code .zip}（根级 SKILL.md）；</li>
 *   <li>解析 YAML frontmatter（name / description / trigger / constraints / tools），
 *       正文即执行步骤（workflow）；缺 name 时依次回退 H1 / 文件名；</li>
 *   <li>skill_code 由名称 slug 化并做唯一化（上限 40，与表结构一致）；</li>
 *   <li>删除时先解绑 {@code agent_skills}，避免 Agent 残留悬空引用。</li>
 * </ul>
 */
@Service
public class SkillServiceImpl implements SkillService {

    /** 上传文件硬上限（压缩包按解压后文本计）。 */
    private static final long MAX_SKILL_FILE_BYTES = 2 * 1024 * 1024L;

    /** zip 条目数上限（防 zip 炸弹）。 */
    private static final int MAX_ZIP_ENTRIES = 200;

    private static final int CODE_MAX_LEN = 40;

    private static final int NAME_MAX_LEN = 80;

    private static final int DESC_MAX_LEN = 500;

    private final WorkflowSkillMapper skillMapper;
    private final ObjectMapper objectMapper;

    /** 删除技能时清理 Agent 绑定；字段注入保持既有构造函数签名（单测兼容）。 */
    @Autowired(required = false)
    private AgentWorkflowSkillMapper agentWorkflowSkillMapper;

    public SkillServiceImpl(WorkflowSkillMapper skillMapper, ObjectMapper objectMapper) {
        this.skillMapper = skillMapper;
        this.objectMapper = objectMapper;
    }

    @Override
    public List<SkillListItem> list() {
        return skillMapper.selectList(Wrappers.<WorkflowSkill>lambdaQuery()
                        .orderByAsc(WorkflowSkill::getId))
                .stream().map(this::toListItem).toList();
    }

    @Override
    public SkillDetail getDetail(long skillId) {
        WorkflowSkill skill = skillMapper.selectById(skillId);
        if (skill == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "Skill 不存在");
        }
        return toDetail(skill);
    }

    @Override
    @Transactional
    public SkillDetail createFromUpload(MultipartFile file) {
        if (file == null || file.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "请选择要上传的技能文件");
        }
        if (file.getSize() > MAX_SKILL_FILE_BYTES) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "技能文件不能超过 2MB");
        }
        String filename = StringUtils.hasText(file.getOriginalFilename())
                ? file.getOriginalFilename().trim() : "SKILL.md";
        String text;
        try {
            byte[] bytes = file.getBytes();
            if (bytes.length > MAX_SKILL_FILE_BYTES) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "技能文件不能超过 2MB");
            }
            text = isZip(filename, bytes)
                    ? readSkillFromZip(bytes)
                    : new String(bytes, StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "读取技能文件失败，请重试");
        }
        if (!StringUtils.hasText(text)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "技能文件为空");
        }

        ParsedSkill parsed = parseSkill(text, filename);
        String code = uniqueSkillCode(parsed.code());

        WorkflowSkill skill = new WorkflowSkill();
        skill.setSkillCode(code);
        skill.setName(truncate(parsed.name(), NAME_MAX_LEN));
        skill.setDescription(truncate(parsed.description(), DESC_MAX_LEN));
        skill.setTriggerText(truncate(parsed.trigger(), DESC_MAX_LEN));
        skill.setWorkflow(truncate(parsed.workflow(), 20000));
        skill.setConstraints(truncate(parsed.constraints(), 8000));
        skill.setRequiredTools(writeStringList(parsed.requiredTools()));
        skill.setPhase("P1");
        skill.setIsActive(true);
        skillMapper.insert(skill);
        return getDetail(skill.getId());
    }

    @Override
    @Transactional
    public void delete(long skillId) {
        WorkflowSkill skill = skillMapper.selectById(skillId);
        if (skill == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "Skill 不存在");
        }
        if (agentWorkflowSkillMapper != null) {
            agentWorkflowSkillMapper.delete(Wrappers.<AgentWorkflowSkill>lambdaQuery()
                    .eq(AgentWorkflowSkill::getSkillId, skillId));
        }
        skillMapper.deleteById(skillId);
    }

    // ---------------------------------------------------------------------
    // 上传解析（Markdown / YAML frontmatter / zip）
    // ---------------------------------------------------------------------

    private boolean isZip(String filename, byte[] bytes) {
        String lower = filename.toLowerCase(Locale.ROOT);
        if (lower.endsWith(".zip")) {
            return true;
        }
        return bytes.length >= 4 && bytes[0] == 'P' && bytes[1] == 'K';
    }

    /** 从 zip 中找根级 SKILL.md（其次任意层级的第一个 SKILL.md）。 */
    private String readSkillFromZip(byte[] bytes) throws IOException {
        String fallback = null;
        int entries = 0;
        try (ZipInputStream zis = new ZipInputStream(new ByteArrayInputStream(bytes))) {
            ZipEntry entry;
            while ((entry = zis.getNextEntry()) != null) {
                if (++entries > MAX_ZIP_ENTRIES) {
                    throw new BusinessException(ResultCode.PARAM_INVALID, "压缩包条目过多");
                }
                if (entry.isDirectory()) {
                    continue;
                }
                String name = entry.getName().replace('\\', '/');
                if (!name.toLowerCase(Locale.ROOT).endsWith("skill.md")) {
                    continue;
                }
                String content = new String(readLimited(zis), StandardCharsets.UTF_8);
                if (!name.contains("/")) {
                    return content;
                }
                if (fallback == null) {
                    fallback = content;
                }
            }
        }
        if (fallback != null) {
            return fallback;
        }
        throw new BusinessException(ResultCode.PARAM_INVALID,
                "zip 中未找到 SKILL.md（需包含根级 SKILL.md）");
    }

    private byte[] readLimited(InputStream input) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        long total = 0;
        int read;
        while ((read = input.read(buffer)) != -1) {
            total += read;
            if (total > MAX_SKILL_FILE_BYTES) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "SKILL.md 内容超过 2MB");
            }
            out.write(buffer, 0, read);
        }
        return out.toByteArray();
    }

    private ParsedSkill parseSkill(String raw, String filename) {
        String text = raw.replace("\uFEFF", "")
                .replace("\r\n", "\n")
                .replace('\r', '\n')
                .trim();
        String[] lines = text.split("\n", -1);
        Map<String, String> frontmatter = new LinkedHashMap<>();
        String body = text;
        if (lines.length > 1 && "---".equals(lines[0].trim())) {
            int end = -1;
            for (int i = 1; i < lines.length; i++) {
                if ("---".equals(lines[i].trim())) {
                    end = i;
                    break;
                }
            }
            if (end > 0) {
                frontmatter = parseFrontmatter(lines, 1, end);
                body = String.join("\n", List.of(lines).subList(end + 1, lines.length)).trim();
            }
        }

        String heading = firstHeading(body);
        String fileBase = baseName(filename);
        String name = firstNonBlank(
                frontmatter.get("name"),
                frontmatter.get("title"),
                heading,
                "SKILL".equalsIgnoreCase(fileBase) ? "" : fileBase,
                "自定义技能");
        String description = firstNonBlank(
                frontmatter.get("description"),
                frontmatter.get("desc"),
                frontmatter.get("summary"),
                firstBodyLine(body),
                "用户上传的技能");
        String trigger = firstNonBlank(
                frontmatter.get("trigger"),
                frontmatter.get("trigger_text"),
                frontmatter.get("when"),
                "");
        String constraints = firstNonBlank(
                frontmatter.get("constraints"),
                frontmatter.get("constraint"),
                "");
        String workflow = firstNonBlank(
                body,
                frontmatter.get("workflow"),
                "");
        List<String> requiredTools = parseToolList(firstNonBlank(
                frontmatter.get("tools"),
                frontmatter.get("required_tools"),
                ""));
        String code = firstNonBlank(
                frontmatter.get("slug"),
                frontmatter.get("skill_code"),
                frontmatter.get("id"),
                slugify(name));
        return new ParsedSkill(name, description, trigger, constraints, workflow,
                requiredTools, code);
    }

    private Map<String, String> parseFrontmatter(String[] lines, int start, int end) {
        Map<String, String> map = new LinkedHashMap<>();
        String key = null;
        StringBuilder value = new StringBuilder();
        for (int i = start; i < end; i++) {
            String line = lines[i];
            if (line == null || line.trim().isEmpty()) {
                continue;
            }
            String trimmed = line.trim();
            if (trimmed.startsWith("- ")) {
                if (key != null) {
                    if (value.length() > 0) {
                        value.append(", ");
                    }
                    value.append(trimmed.substring(2).trim());
                }
                continue;
            }
            int colon = line.indexOf(':');
            if (colon <= 0) {
                continue;
            }
            if (key != null) {
                map.put(key, stripQuotes(value.toString()));
            }
            key = line.substring(0, colon).trim().toLowerCase(Locale.ROOT);
            value = new StringBuilder(line.substring(colon + 1).trim());
        }
        if (key != null) {
            map.put(key, stripQuotes(value.toString()));
        }
        return map;
    }

    private List<String> parseToolList(String raw) {
        String text = raw == null ? "" : raw.trim();
        if (text.isEmpty()) {
            return List.of();
        }
        text = text.replace("[", "").replace("]", "");
        Set<String> tools = new LinkedHashSet<>();
        for (String item : text.split(",")) {
            String tool = stripQuotes(item.trim());
            if (!tool.isEmpty() && tool.matches("^[A-Za-z0-9_-]{1,64}$")) {
                tools.add(tool);
            }
        }
        return new ArrayList<>(tools);
    }

    private String uniqueSkillCode(String rawCode) {
        String base = truncate(rawCode, CODE_MAX_LEN);
        String candidate = base;
        int suffix = 2;
        while (skillMapper.selectCount(Wrappers.<WorkflowSkill>lambdaQuery()
                .eq(WorkflowSkill::getSkillCode, candidate)) > 0) {
            String prefix = truncate(base, CODE_MAX_LEN - 4);
            candidate = prefix + "_" + suffix;
            suffix++;
            if (suffix > 99) {
                candidate = prefix + "_" + Long.toString(System.currentTimeMillis(), 36);
                break;
            }
        }
        return candidate;
    }

    private String slugify(String value) {
        String slug = (value == null ? "" : value)
                .toLowerCase(Locale.ROOT)
                .replaceAll("[^a-z0-9]+", "_")
                .replaceAll("^_+|_+$", "");
        if (slug.isEmpty()) {
            return "custom_" + Long.toString(System.currentTimeMillis(), 36);
        }
        return truncate(slug, CODE_MAX_LEN);
    }

    private String firstHeading(String body) {
        if (body == null) {
            return "";
        }
        for (String line : body.split("\n")) {
            String trimmed = line.trim();
            if (trimmed.startsWith("# ")) {
                return trimmed.substring(2).trim();
            }
        }
        return "";
    }

    private String firstBodyLine(String body) {
        if (body == null) {
            return "";
        }
        for (String line : body.split("\n")) {
            String trimmed = line.trim();
            if (trimmed.isEmpty() || trimmed.startsWith("#") || trimmed.startsWith("---")) {
                continue;
            }
            return truncate(trimmed.replaceAll("[*_`>]", "").trim(), 200);
        }
        return "";
    }

    private String baseName(String filename) {
        String name = filename == null ? "" : filename.replace('\\', '/');
        int slash = name.lastIndexOf('/');
        if (slash >= 0) {
            name = name.substring(slash + 1);
        }
        int dot = name.lastIndexOf('.');
        return dot > 0 ? name.substring(0, dot) : name;
    }

    private String stripQuotes(String value) {
        String text = value == null ? "" : value.trim();
        if (text.length() >= 2
                && ((text.startsWith("\"") && text.endsWith("\""))
                || (text.startsWith("'") && text.endsWith("'")))) {
            return text.substring(1, text.length() - 1).trim();
        }
        return text;
    }

    private String firstNonBlank(String... values) {
        for (String value : values) {
            if (StringUtils.hasText(value)) {
                return value.trim();
            }
        }
        return "";
    }

    private String truncate(String value, int max) {
        if (value == null) {
            return null;
        }
        String text = value.trim();
        if (text.isEmpty()) {
            return null;
        }
        return text.length() <= max ? text : text.substring(0, max);
    }

    private String writeStringList(List<String> values) {
        if (values == null || values.isEmpty()) {
            return null;
        }
        try {
            return objectMapper.writeValueAsString(values);
        } catch (RuntimeException e) {
            return null;
        }
    }

    /** 解析结果（解析阶段的中间态，不落库）。 */
    private record ParsedSkill(String name, String description, String trigger,
                               String constraints, String workflow,
                               List<String> requiredTools, String code) {
    }

    // ---------------------------------------------------------------------
    // 出参装配
    // ---------------------------------------------------------------------

    private SkillDetail toDetail(WorkflowSkill skill) {
        SkillDetail detail = new SkillDetail();
        detail.setId(skill.getId());
        detail.setSkillCode(skill.getSkillCode());
        detail.setName(skill.getName());
        detail.setDescription(skill.getDescription());
        detail.setTriggerText(skill.getTriggerText());
        detail.setWorkflow(skill.getWorkflow());
        detail.setConstraints(skill.getConstraints());
        detail.setRequiredTools(parseStringList(skill.getRequiredTools()));
        detail.setPhase(skill.getPhase());
        detail.setIsActive(skill.getIsActive());
        return detail;
    }

    private SkillListItem toListItem(WorkflowSkill skill) {
        SkillListItem item = new SkillListItem();
        item.setId(skill.getId());
        item.setSkillCode(skill.getSkillCode());
        item.setName(skill.getName());
        item.setDescription(skill.getDescription());
        item.setTriggerText(skill.getTriggerText());
        item.setPhase(skill.getPhase());
        item.setIsActive(skill.getIsActive());
        return item;
    }

    private List<String> parseStringList(String json) {
        if (json == null || json.isBlank()) return null;
        try {
            List<Object> raw = objectMapper.readValue(json, List.class);
            return raw.stream().filter(v -> v != null).map(String::valueOf).toList();
        } catch (RuntimeException e) {
            return null;
        }
    }
}
