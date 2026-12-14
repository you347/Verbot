package com.verbot.workspace.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.service.WorkspacePathGuard;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ThreadLocalRandom;

/**
 * 工作区选择解析器：宿主目录 ↔ 容器目录映射 + 默认工作区懒创建。
 *
 * <p>部署形态与路径真源：</p>
 * <ul>
 *   <li><b>容器单机</b>：宿主机目录（{@code verbot.workspace.host-root}）bind mount 到容器
 *       {@code verbot.workspace.container-root}（默认 {@code /workspaces}）。原生文件夹选择器
 *       （Tauri）拿到的是宿主绝对路径，必须经本类映射为容器路径后才能交给 Agent 使用。</li>
 *   <li><b>开发机</b>：不配置 host-root，路径按原样交给
 *       {@link WorkspacePathGuard}（仍受 {@code verbot.workspace.allowed-roots} 约束）。</li>
 * </ul>
 *
 * <p>安全边界（本类只做「映射」，白名单仍在 Guard）：</p>
 * <ol>
 *   <li>配置 host-root 时，输入必须落在 host-root 之内 → 映射为 {@code containerRoot/<relative>}；
 *       或输入本身已是容器路径（容器内 JVM 才能看到）→ 透传；其余一律 403，绝不返回宿主根之外的
 *       任何信息；</li>
 *   <li>映射结果必须仍在 container-root 字符串前缀内（防 {@code ..} 穿透）；</li>
 *   <li>最终路径一律再过 {@link WorkspacePathGuard#normalizeWorkspace(String)}：真实存在、是目录、
 *       无链接跳转、不在系统敏感根、位于 {@code allowed-roots} 内。原生选择器因此不能绕过白名单。</li>
 * </ol>
 *
 * <p>默认工作区（用户不选时）：{@code resolve} 只读、不建目录；{@link #resolveForCreate(String)}
 * 在默认根下创建 {@code yyyyMMdd-HHmmss-<4 位随机>}，同一请求内只解析一次，
 * 目录已存在时复用（{@link Files#createDirectories} 幂等），因此重试不会失败也不会叠建。</p>
 */
@Component
public class WorkspacePathResolver {

    private static final Logger log = LoggerFactory.getLogger(WorkspacePathResolver.class);

    /** 容器内工作区挂载点默认值（与主线 compose 的 volumes 目标一致）。 */
    public static final String DEFAULT_CONTAINER_ROOT = "/workspaces";

    /** 整盘挂载的容器根默认值（宿主 C:/ → /host/c，D:/ → /host/d …）。 */
    public static final String DEFAULT_DRIVE_CONTAINER_ROOT = "/host";

    /** 产出目录在容器内的挂载点默认值（嵌套挂载，反查宿主路径时必须先于 container-root）。 */
    public static final String DEFAULT_OUTPUT_CONTAINER_ROOT = "/workspaces/output";

    /** 开发机默认宿主根（相对启动目录；容器内不可用时自动改用 container-root）。 */
    public static final String DEFAULT_HOST_DIR = ".run/verbot-workspace";

    /** 默认工作区目录名格式（本地时区）。 */
    private static final DateTimeFormatter NAME_FORMAT = DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss");

    /** 随机后缀字符集（小写十六进制，避免大小写敏感文件系统歧义）。 */
    private static final int SUFFIX_BOUND = 0x10000;

    private final WorkspacePathGuard guard;

    /**
     * 宿主工作区根（可为 null = 不做宿主映射）。
     *
     * <p>只用于诊断；跨 OS 映射一律用 {@link #hostRootText}（Java 可能跑在 Linux
     * 容器里，而选择器传入的是 Windows 宿主路径，{@link Path} 会把 {@code C:\…}
     * 当成相对路径）。</p>
     */
    private final Path hostRoot;

    /** 宿主根的可移植文本形式（正斜杠、无尾斜杠；空 = 不做宿主映射）。 */
    private final String hostRootText;

    /** 容器工作区根（字符串形式，形如 {@code /workspaces}，已去尾部斜杠）。 */
    private final String containerRoot;

    /** 额外盘符挂载的容器根（形如 {@code /host}，已去尾部斜杠）。 */
    private final String driveContainerRoot;

    /** 允许映射的宿主盘符（大写，如 {@code C}、{@code D}）；空 = 不开放整盘。 */
    private final List<String> driveLetters;

    /** 产出目录的宿主根（嵌套挂载；null = 不做单独映射）。 */
    private final String outputHostRootText;

    /** 产出目录的容器根（默认 {@code /workspaces/output}）。 */
    private final String outputContainerRoot;

    /** 默认工作区根（懒创建目录的父目录，绝对、归一化）。 */
    private final Path defaultRoot;

    @Autowired
    public WorkspacePathResolver(
            WorkspacePathGuard guard,
            @Value("${verbot.workspace.host-root:}") String hostRoot,
            @Value("${verbot.workspace.container-root:" + DEFAULT_CONTAINER_ROOT + "}") String containerRoot,
            @Value("${verbot.workspace.default-dir:}") String defaultDir,
            @Value("${verbot.workspace.host-drives:}") String hostDrives,
            @Value("${verbot.workspace.host-drive-container-root:/host}") String driveContainerRoot,
            @Value("${verbot.workspace.output-host-root:}") String outputHostRoot,
            @Value("${verbot.workspace.output-container-root:" + DEFAULT_OUTPUT_CONTAINER_ROOT + "}")
            String outputContainerRoot) {
        this(guard, parseHostRoot(hostRoot), normalizeContainerRoot(containerRoot),
                resolveDefaultRoot(defaultDir, normalizeContainerRoot(containerRoot)),
                parseDriveLetters(hostDrives), normalizeContainerRoot(driveContainerRoot),
                parseHostRoot(outputHostRoot), normalizeContainerRoot(outputContainerRoot));
    }

    /** 显式构造（单测注入临时目录；不访问 Spring 配置）。 */
    public WorkspacePathResolver(WorkspacePathGuard guard, Path hostRoot,
                                 String containerRoot, Path defaultRoot) {
        this(guard, hostRoot == null ? null : parseHostRoot(hostRoot.toString()),
                normalizeContainerRoot(containerRoot), defaultRoot, List.of(), DEFAULT_DRIVE_CONTAINER_ROOT,
                null, DEFAULT_OUTPUT_CONTAINER_ROOT);
    }

    /**
     * 文本构造（单测/兼容旧调用）：宿主根、容器根、默认根都以文本传入；不开放整盘。
     */
    public WorkspacePathResolver(WorkspacePathGuard guard, String hostRoot,
                                 String containerRoot, String defaultDir) {
        this(guard, parseHostRoot(hostRoot), normalizeContainerRoot(containerRoot),
                resolveDefaultRoot(defaultDir, normalizeContainerRoot(containerRoot)),
                List.of(), DEFAULT_DRIVE_CONTAINER_ROOT, null, DEFAULT_OUTPUT_CONTAINER_ROOT);
    }

    /**
     * 文本构造：宿主根按调用方文本解析（不要求本机 OS 能解析该路径）。
     *
     * <p>用于「Linux 容器 + Windows 宿主」的跨 OS 映射测试与部署。</p>
     */
    public static WorkspacePathResolver forPortableHostRoot(
            WorkspacePathGuard guard, String hostRoot, String containerRoot,
            Path defaultRoot) {
        return new WorkspacePathResolver(guard, parseHostRoot(hostRoot),
                normalizeContainerRoot(containerRoot), defaultRoot, List.of(),
                DEFAULT_DRIVE_CONTAINER_ROOT, null, DEFAULT_OUTPUT_CONTAINER_ROOT);
    }

    /**
     * 支持「宿主盘符 → 容器挂载点」的构造（单测/诊断用）。
     *
     * @param driveLetters 形如 {@code ["C","D"]}；容器路径为 {@code /host/c}、{@code /host/d}
     */
    public static WorkspacePathResolver forPortableDrives(
            WorkspacePathGuard guard, String hostRoot, String containerRoot,
            Path defaultRoot, List<String> driveLetters, String driveContainerRoot) {
        return new WorkspacePathResolver(guard, parseHostRoot(hostRoot),
                normalizeContainerRoot(containerRoot), defaultRoot,
                parseDriveLetters(String.join(",", driveLetters)),
                normalizeContainerRoot(driveContainerRoot),
                null, DEFAULT_OUTPUT_CONTAINER_ROOT);
    }

    private WorkspacePathResolver(WorkspacePathGuard guard, String hostRootText,
                                  String containerRoot, Path defaultRoot,
                                  List<String> driveLetters, String driveContainerRoot,
                                  String outputHostRootText, String outputContainerRoot) {
        this.guard = guard;
        this.hostRootText = hostRootText;
        this.hostRoot = hostRootText == null ? null : Paths.get(hostRootText);
        this.containerRoot = normalizeContainerRoot(containerRoot);
        this.driveContainerRoot = normalizeContainerRoot(driveContainerRoot);
        this.driveLetters = List.copyOf(driveLetters);
        this.outputHostRootText = outputHostRootText;
        this.outputContainerRoot = normalizeContainerRoot(outputContainerRoot);
        this.defaultRoot = (defaultRoot == null
                ? Paths.get(DEFAULT_HOST_DIR)
                : defaultRoot).toAbsolutePath().normalize();
    }

    /**
     * 开发机兜底实例：不做宿主映射，默认根 = {@code .run/verbot-workspace}。
     *
     * <p>供未注入 Spring 的纯单测使用（生产由容器注入 {@link #WorkspacePathResolver}）。</p>
     */
    public static WorkspacePathResolver devDefaults(WorkspacePathGuard guard) {
        return forPortableHostRoot(guard, null, DEFAULT_CONTAINER_ROOT,
                Paths.get(DEFAULT_HOST_DIR));
    }

    /**
     * 解析结果（只读）。
     *
     * @param inputPath      调用方原样传入的路径（空串 = 未选择）
     * @param normalizedPath 规范化后的最终工作区（Agent/Python 使用的路径真源；空串 = 待懒创建）
     * @param displayPath    UI 展示用路径（与 normalizedPath 同值，便于未来加「相对挂载点」展示）
     * @param hostPath       宿主机可打开的路径（容器部署为 host-root 反向映射；开发机与 normalized 同值）
     * @param lazyDefault    是否「默认工作区」语义（首次发送时才真正建目录）
     */
    public record Resolved(String inputPath, String normalizedPath, String displayPath,
                           String hostPath, boolean lazyDefault) {

        /** 未选择工作区（只读解析口径：不建目录）。 */
        public static Resolved unselected() {
            return new Resolved("", "", "", "", true);
        }

        public boolean isEmpty() {
            return normalizedPath == null || normalizedPath.isBlank();
        }
    }

    // ---------------------------------------------------------------------
    // 对外
    // ---------------------------------------------------------------------

    /**
     * 只读解析：宿主路径 → 容器路径（或容器路径透传），**不创建任何目录**。
     *
     * @param raw 用户选择的路径；空白返回 {@link Resolved#unselected()}
     * @throws BusinessException 40001 非法/不存在/越界白名单；40301 不在宿主根内
     */
    public Resolved resolve(String raw) {
        if (raw == null || raw.isBlank()) {
            return Resolved.unselected();
        }
        String input = raw.trim();
        String portable = parsePortableAbsolute(input, "工作区路径");

        // 0) 产出目录是嵌套挂载：必须先于主工作区根映射（宿主 output → /workspaces/output）
        if (outputHostRootText != null) {
            String mapped = mapHostToContainer(portable, outputHostRootText, outputContainerRoot);
            if (mapped != null) {
                return resolved(input, guard.normalizeWorkspace(mapped));
            }
        }

        // 1) 专用工作区根映射（旧行为，优先）
        if (hostRootText != null) {
            String mapped = mapHostToContainer(portable, hostRootText, containerRoot);
            if (mapped != null) {
                return resolved(input, guard.normalizeWorkspace(mapped));
            }
        }

        // 2) 整盘映射（桌面端选择任意本地磁盘项目，additive）
        for (String drive : driveLetters) {
            String mapped = mapHostToContainer(portable, drive + ":", driveMountRoot(drive));
            if (mapped != null) {
                return resolved(input, guard.normalizeWorkspace(mapped));
            }
        }

        if (isContainerPath(portable)) {
            return resolved(input, guard.normalizeWorkspace(portable));
        }

        // 未做任何宿主映射（开发机直跑）：沿用旧行为，交给白名单校验
        if (hostRootText == null && driveLetters.isEmpty()) {
            return resolved(input, guard.normalizeWorkspace(input));
        }

        // 不泄露宿主根配置：只说明「不在允许范围内」
        log.warn("工作区既不在宿主根内也不是容器路径，拒绝：{}", input);
        throw new BusinessException(ResultCode.FORBIDDEN, "工作区不在允许的宿主根目录内");
    }

    /**
     * 建任务前解析：空路径 → 在默认根下懒创建时间戳目录（一次），非空 → 等同 {@link #resolve}。
     *
     * @throws BusinessException 40001 路径非法/越界白名单；40301 不在宿主根内；50001 目录创建失败
     */
    public Resolved resolveForCreate(String raw) {
        if (raw != null && !raw.isBlank()) {
            return resolve(raw);
        }
        return createDefaultWorkspace();
    }

    /**
     * 在默认根下创建 {@code yyyyMMdd-HHmmss-xxxx} 目录并返回 canonical 路径。
     *
     * <p>目录已存在时直接复用（{@link Files#createDirectories} 幂等），不会抛错也不会叠建。</p>
     */
    public Resolved createDefaultWorkspace() {
        return createDefaultWorkspace(LocalDateTime.now(), randomSuffix());
    }

    /** 可注入时间/后缀的创建（单测断言命名与「重复调用不重复建目录」）。 */
    public Resolved createDefaultWorkspace(LocalDateTime at, String suffix) {
        String name = defaultWorkspaceName(at, suffix);
        Path dir = defaultRoot.resolve(name).normalize();
        if (!dir.startsWith(defaultRoot)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "默认工作区分辨率非法");
        }
        try {
            Files.createDirectories(dir);
        } catch (IOException | SecurityException e) {
            log.error("默认工作区创建失败：{}", dir, e);
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "默认工作区创建失败");
        }
        String canonical = guard.normalizeWorkspace(dir.toString());
        return new Resolved("", canonical, canonical, toHostPath(canonical), true);
    }

    /**
     * 容器路径 → 宿主机路径（反向映射，供「打开资源管理器」）。
     *
     * <p>未配置 host-root（开发机）时原样返回规范化路径；已配置时把
     * {@code containerRoot/...} 还原为 {@code hostRoot/...}；不属于容器根且
     * 不是宿主路径的输入原样返回（调用方仅用于展示/打开，不做安全判定）。</p>
     */
    public String toHostPath(String workspacePath) {
        if (workspacePath == null || workspacePath.isBlank()) {
            return "";
        }
        String path = lexicalNormalize(workspacePath);
        // 产出目录（嵌套挂载）：/workspaces/output → 宿主 output 根；必须先于主工作区根
        if (outputHostRootText != null) {
            if (path.equals(outputContainerRoot)) {
                return outputHostRootText;
            }
            if (path.startsWith(outputContainerRoot + "/")) {
                String relative = path.substring(outputContainerRoot.length() + 1);
                return lexicalNormalize(outputHostRootText + "/" + relative);
            }
        }
        // 整盘挂载：/host/c/... → C:/...
        for (String drive : driveLetters) {
            String mountRoot = driveMountRoot(drive);
            if (path.equals(mountRoot)) {
                return drive + ":/";
            }
            if (path.startsWith(mountRoot + "/")) {
                String relative = path.substring(mountRoot.length() + 1);
                return lexicalNormalize(drive + ":/" + relative);
            }
        }
        if (hostRootText == null) {
            return path;
        }
        if (path.equals(containerRoot)) {
            return hostRootText;
        }
        if (path.startsWith(containerRoot + "/")) {
            String relative = path.substring(containerRoot.length() + 1);
            return lexicalNormalize(hostRootText + "/" + relative);
        }
        return path;
    }

    /** 默认工作区目录名：{@code yyyyMMdd-HHmmss-<suffix>}（suffix 已净化）。 */
    public static String defaultWorkspaceName(LocalDateTime at, String suffix) {
        String tail = suffix == null ? "" : suffix.trim().toLowerCase(Locale.ROOT)
                .replaceAll("[^a-z0-9]", "");
        if (tail.isEmpty()) {
            tail = randomSuffix();
        }
        return NAME_FORMAT.format(at) + "-" + tail;
    }

    /** 默认工作区根（诊断/测试用）。 */
    public Path defaultRoot() {
        return defaultRoot;
    }

    /** 容器工作区根（诊断/测试用）。 */
    public String containerRoot() {
        return containerRoot;
    }

    /** 宿主工作区根；未配置为 null。 */
    public Path hostRoot() {
        return hostRoot;
    }

    // ---------------------------------------------------------------------
    // 内部实现
    // ---------------------------------------------------------------------

    /**
     * 解析结果装配：拒绝「整个挂载根/磁盘根」作为工作区（必须选具体项目文件夹）。
     */
    private Resolved resolved(String input, String canonical) {
        if (samePath(canonical, containerRoot)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "请选择工作区根目录下的具体项目文件夹，不能直接使用根目录");
        }
        for (String drive : driveLetters) {
            if (samePath(canonical, driveMountRoot(drive))) {
                throw new BusinessException(ResultCode.PARAM_INVALID,
                        "请选择磁盘中的具体项目文件夹，不能直接使用磁盘根目录");
            }
        }
        return new Resolved(input, canonical, canonical, toHostPath(canonical), false);
    }

    /** 路径等价判断：统一正斜杠并忽略 Windows 盘符大小写（canonical 可能是反斜杠形式）。 */
    private static boolean samePath(String left, String right) {
        String a = lexicalNormalize(left);
        String b = lexicalNormalize(right);
        boolean windows = isWindowsAbsolute(a) || isWindowsAbsolute(b);
        return windows ? a.equalsIgnoreCase(b) : a.equals(b);
    }

    /** 宿主路径 → 容器路径；不在宿主根内返回 null（由调用方决定透传或拒绝）。 */
    private String mapHostToContainer(String portable, String hostRoot, String containerRoot) {
        String root = hostRoot;
        boolean windows = isWindowsAbsolute(root) || isWindowsAbsolute(portable);
        boolean same = windows ? portable.equalsIgnoreCase(root) : portable.equals(root);
        if (same) {
            return containerRoot;
        }
        boolean under = windows
                ? portable.regionMatches(true, 0, root + "/", 0, root.length() + 1)
                : portable.startsWith(root + "/");
        if (!under) {
            return null;
        }
        String relative = portable.substring(root.length() + 1);
        if (relative.isEmpty() || relative.startsWith("..") || relative.contains("/../")) {
            throw new BusinessException(ResultCode.FORBIDDEN, "工作区不在允许的宿主根目录内");
        }
        String mapped = lexicalNormalize(containerRoot + "/" + relative);
        if (!mapped.equals(containerRoot) && !mapped.startsWith(containerRoot + "/")) {
            throw new BusinessException(ResultCode.FORBIDDEN, "工作区不在允许的容器根目录内");
        }
        return mapped;
    }

    /** 输入是否已经是容器路径（容器内 JVM 的挂载点路径：/workspaces 或 /host/x）。 */
    private boolean isContainerPath(String portable) {
        if (portable.equals(containerRoot) || portable.startsWith(containerRoot + "/")) {
            return true;
        }
        for (String drive : driveLetters) {
            String mountRoot = driveMountRoot(drive);
            if (portable.equals(mountRoot) || portable.startsWith(mountRoot + "/")) {
                return true;
            }
        }
        return false;
    }

    /** 盘符在容器内的挂载点（{@code C} → {@code /host/c}）。 */
    private String driveMountRoot(String drive) {
        return driveContainerRoot + "/" + drive.toLowerCase(Locale.ROOT);
    }

    /** 解析盘符列表：接受 {@code "C,D,E"} / {@code "C;D"} / {@code "C:\"} 等写法。 */
    private static List<String> parseDriveLetters(String raw) {
        if (raw == null || raw.isBlank()) {
            return List.of();
        }
        List<String> letters = new ArrayList<>();
        for (String token : raw.split("[;,\\s]+")) {
            String value = token.trim().toUpperCase(Locale.ROOT)
                    .replace(":", "").replace("\\", "").replace("/", "");
            if (value.length() == 1 && value.charAt(0) >= 'A' && value.charAt(0) <= 'Z'
                    && !letters.contains(value)) {
                letters.add(value);
            }
        }
        return List.copyOf(letters);
    }

    /**
     * 解析绝对路径（不依赖运行 OS）：
     * 接受 POSIX {@code /...} 与 Windows 盘符 {@code C:\...}/{@code C:/...}；
     * 拒绝相对路径与 UNC/网络路径（不触碰远端文件系统）。
     */
    private static String parsePortableAbsolute(String raw, String label) {
        String text = raw.trim();
        if (text.startsWith("\\\\") || text.startsWith("//")) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "不支持 UNC/网络路径作为" + label);
        }
        boolean posix = text.startsWith("/");
        boolean windows = isWindowsAbsolute(text);
        if (!posix && !windows) {
            throw new BusinessException(ResultCode.PARAM_INVALID, label + "必须是绝对路径");
        }
        String portable = lexicalNormalize(text);
        if (posix && !portable.startsWith("/")) {
            throw new BusinessException(ResultCode.PARAM_INVALID, label + "非法");
        }
        if (windows && !isWindowsAbsolute(portable)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, label + "非法");
        }
        return portable;
    }

    /** Windows 盘符绝对路径（{@code C:\} 或 {@code C:/}）。 */
    private static boolean isWindowsAbsolute(String value) {
        return value != null && value.length() >= 3
                && Character.isLetter(value.charAt(0)) && value.charAt(1) == ':'
                && (value.charAt(2) == '/' || value.charAt(2) == '\\');
    }

    /**
     * 词典级归一化：统一正斜杠、折叠 {@code .}/{@code ..}、去尾斜杠。
     * 不访问文件系统，因此可在 Linux 容器内处理 Windows 宿主路径。
     */
    private static String lexicalNormalize(String raw) {
        String value = raw.trim().replace('\\', '/');
        String prefix = "";
        if (isWindowsAbsolute(value)) {
            prefix = value.substring(0, 2).toUpperCase(Locale.ROOT);
            value = value.substring(2);
        }
        Deque<String> segments = new ArrayDeque<>();
        for (String part : value.split("/")) {
            if (part.isEmpty() || ".".equals(part)) {
                continue;
            }
            if ("..".equals(part)) {
                if (!segments.isEmpty()) {
                    segments.removeLast();
                }
                continue;
            }
            segments.addLast(part);
        }
        String joined = String.join("/", segments);
        if (prefix.isEmpty()) {
            return "/" + joined;
        }
        return prefix + "/" + joined;
    }

    private static String parseHostRoot(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String text = raw.trim();
        if (text.startsWith("\\\\") || text.startsWith("//")) {
            log.warn("忽略 UNC 宿主根 verbot.workspace.host-root（不做宿主映射）");
            return null;
        }
        if (!text.startsWith("/") && !isWindowsAbsolute(text)) {
            log.warn("忽略非绝对路径的 verbot.workspace.host-root：{}（不做宿主映射）", raw);
            return null;
        }
        return lexicalNormalize(text);
    }

    /** 容器根归一化：统一正斜杠、去尾部斜杠、缺省值兜底。 */
    private static String normalizeContainerRoot(String raw) {
        String value = raw == null ? "" : raw.trim().replace('\\', '/');
        while (value.length() > 1 && value.endsWith("/")) {
            value = value.substring(0, value.length() - 1);
        }
        return value.isEmpty() ? DEFAULT_CONTAINER_ROOT : value;
    }

    /**
     * 默认工作区根：显式配置优先；否则容器内（container-root 真实存在）用挂载点，
     * 开发机回落到项目 {@code .run/verbot-workspace}。
     */
    private static Path resolveDefaultRoot(String defaultDir, String containerRoot) {
        if (defaultDir != null && !defaultDir.isBlank()) {
            return Paths.get(defaultDir.trim()).toAbsolutePath().normalize();
        }
        Path container = Paths.get(containerRoot);
        if (Files.isDirectory(container)) {
            return container.toAbsolutePath().normalize();
        }
        return Paths.get(DEFAULT_HOST_DIR).toAbsolutePath().normalize();
    }

    private static String randomSuffix() {
        return String.format(Locale.ROOT, "%04x", ThreadLocalRandom.current().nextInt(SUFFIX_BOUND));
    }
}