package com.verbot.task.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * 工作区与产出文件路径边界（V2-A2）。
 *
 * <p>职责：把「任务工作区」与「产出文件」的路径校验收敛到一处，供任务创建、mandate 签发、
 * 派发前复核、输出登记与输出读取共用。</p>
 *
 * <p>校验顺序（工作区）：</p>
 * <ol>
 *   <li>非空白；</li>
 *   <li>绝对路径（拒绝 UNC/网络路径与文件系统根）；</li>
 *   <li>{@code toRealPath} 存在且为目录；</li>
 *   <li>逐段拒绝 symlink/junction/reparse point（比较每段 lexical 路径与 realpath）；</li>
 *   <li>拒绝系统/敏感目录与用户主目录本身、其他用户主目录；</li>
 *   <li>配置了 {@code verbot.workspace.allowed-roots} 时，canonical 必须位于其中。</li>
 * </ol>
 *
 * <p>产出文件额外要求：常规文件（非目录、非链接），且 canonical 位于任务 workspace 或
 * {@code verbot.output.allowed-roots} 之内。错误信息不拼接服务器绝对路径。</p>
 *
 * <p>配置为空时：workspace 仍拒绝系统/敏感根；output 仅允许任务 workspace（无任务时拒绝）。
 * 这是卡 V2-A2 的既定口径（fail-closed）。</p>
 */
@Component
public class WorkspacePathGuard {

    private static final Logger log = LoggerFactory.getLogger(WorkspacePathGuard.class);

    /** 拒绝整个子树的系统目录（按 canonical 路径前缀判断）。 */
    private final List<Path> sensitiveRoots;

    /** 只拒绝自身、不拒绝子树（例如当前用户主目录本身）。 */
    private final Path userHome;

    private final List<Path> workspaceAllowedRoots;

    private final List<Path> outputAllowedRoots;

    @Autowired
    public WorkspacePathGuard(
            @Value("${verbot.workspace.allowed-roots:}") String workspaceAllowedRoots,
            @Value("${verbot.output.allowed-roots:}") String outputAllowedRoots) {
        this(parseRootTokens(workspaceAllowedRoots), parseRootTokens(outputAllowedRoots),
                Paths.get(System.getProperty("user.home", ".")).toAbsolutePath().normalize());
    }

    /** 显式构造（单测注入临时目录与合成 user.home；不访问 Spring 配置）。 */
    public WorkspacePathGuard(List<String> workspaceAllowedRoots,
                              List<String> outputAllowedRoots,
                              Path userHome) {
        this.workspaceAllowedRoots = canonicalizeRoots(workspaceAllowedRoots);
        this.outputAllowedRoots = canonicalizeRoots(outputAllowedRoots);
        this.userHome = userHome == null
                ? Paths.get(System.getProperty("user.home", ".")).toAbsolutePath().normalize()
                : userHome.toAbsolutePath().normalize();
        this.sensitiveRoots = collectSensitiveRoots();
    }

    /** 默认（空白配置）实例：workspace 仅系统根/链接/跨用户检查，output 仅任务 workspace。 */
    public static WorkspacePathGuard defaults() {
        return new WorkspacePathGuard(List.of(), List.of(),
                Paths.get(System.getProperty("user.home", ".")).toAbsolutePath().normalize());
    }

    /**
     * 校验并返回 canonical 工作区（真实路径，保留磁盘大小写）。
     *
     * @throws BusinessException {@link ResultCode#PARAM_INVALID}：空白/相对/不存在/非目录/
     *                           链接逃逸/系统敏感根/跨用户/允许根之外
     */
    public String normalizeWorkspace(String raw) {
        Path real = requireTrustedDirectory(raw);
        if (!workspaceAllowedRoots.isEmpty() && !isWithinAny(real, workspaceAllowedRoots)) {
            log.warn("工作区不在 verbot.workspace.allowed-roots 内，拒绝：{}", real);
            throw invalid("工作区不在允许的根目录内");
        }
        return real.toString();
    }

    /**
     * 校验产出登记文件：绝对、常规文件、非链接、canonical 位于任务 workspace 或 output 允许根。
     *
     * @param raw             回调上报的文件路径
     * @param taskWorkspaceRaw 任务绑定的工作区（可空：无任务时只用 output 允许根）
     * @return canonical 路径（供快照读取；不改变 outputs.file_path 存储原值）
     */
    public String normalizeRegisteredOutput(String raw, String taskWorkspaceRaw) {
        Path real = requireRegularFile(raw);
        List<Path> roots = outputRootsFor(taskWorkspaceRaw, true);
        if (roots.isEmpty()) {
            throw invalid("未绑定任务且未配置产出允许目录，拒绝登记产出");
        }
        if (!isWithinAny(real, roots)) {
            log.warn("产出文件不在任务工作区/产出允许根内，拒绝登记：{}", real);
            throw invalid("产出文件不在任务工作区或允许的产出目录内");
        }
        return real.toString();
    }

    /**
     * 读取复核：返回可读取的 live 文件 canonical 路径。
     *
     * @param strict true = 记录绑定任务且任务工作区可用，必须位于任务 workspace/output 允许根；
     *               false = 旧行/无 task 行兼容，只要求绝对、常规文件、非链接
     */
    public Path resolveReadableOutput(String raw, String taskWorkspaceRaw, boolean strict) {
        // 读取语义沿用既有契约：磁盘文件缺失是 404，不是 400。
        Path real = requireRegularFile(raw, true);
        if (!strict) {
            return real;
        }
        List<Path> roots = outputRootsFor(taskWorkspaceRaw, true);
        if (!isWithinAny(real, roots)) {
            log.warn("产出读取越根，拒绝：{}", real);
            throw invalid("产出文件不在任务工作区或允许的产出目录内");
        }
        return real;
    }

    /** 两个 canonical 路径是否同一（Windows 大小写不敏感；比较前须先 normalizeWorkspace）。 */
    public boolean sameCanonical(String canonicalA, String canonicalB) {
        if (canonicalA == null || canonicalB == null) {
            return false;
        }
        try {
            return Paths.get(canonicalA).equals(Paths.get(canonicalB));
        } catch (InvalidPathException e) {
            return false;
        }
    }

    /** 配置的 workspace 允许根（报告/诊断用，canonical）。 */
    public List<Path> workspaceAllowedRoots() {
        return workspaceAllowedRoots;
    }

    /** 配置的 output 允许根（报告/诊断用，canonical）。 */
    public List<Path> outputAllowedRoots() {
        return outputAllowedRoots;
    }

    // ---------------------------------------------------------------------
    // 内部实现
    // ---------------------------------------------------------------------

    private Path requireTrustedDirectory(String raw) {
        if (raw == null || raw.isBlank()) {
            throw invalid("工作区路径不能为空");
        }
        Path lexical = parseAbsolute(raw, "工作区路径");
        Path root = lexical.getRoot();
        if (root == null || lexical.equals(root)) {
            throw invalid("工作区不能是文件系统根目录");
        }
        if (!Files.exists(lexical, LinkOption.NOFOLLOW_LINKS)) {
            throw invalid("工作区不存在");
        }
        assertNoLinks(lexical);
        Path real;
        try {
            real = lexical.toRealPath();
        } catch (IOException e) {
            throw invalid("工作区不可访问");
        }
        if (!Files.isDirectory(real, LinkOption.NOFOLLOW_LINKS)) {
            throw invalid("工作区不是目录");
        }
        if (isSensitive(real) || isCrossUserHome(real)) {
            log.warn("拒绝系统/敏感/跨用户工作区：{}", real);
            throw invalid("工作区不能是系统/敏感目录或其他用户目录");
        }
        return real;
    }

    private Path requireRegularFile(String raw) {
        return requireRegularFile(raw, false);
    }

    private Path requireRegularFile(String raw, boolean missingAsNotFound) {
        if (raw == null || raw.isBlank()) {
            throw invalid("产出文件路径不能为空");
        }
        Path lexical = parseAbsolute(raw, "产出文件路径");
        if (!Files.exists(lexical, LinkOption.NOFOLLOW_LINKS)) {
            if (missingAsNotFound) {
                throw new BusinessException(ResultCode.NOT_FOUND, "产出文件不可读或已不在磁盘上");
            }
            throw invalid("产出文件不存在");
        }
        assertNoLinks(lexical);
        Path real;
        try {
            real = lexical.toRealPath();
        } catch (IOException e) {
            throw invalid("产出文件不可访问");
        }
        if (!Files.isRegularFile(real, LinkOption.NOFOLLOW_LINKS)) {
            throw invalid("产出文件不是常规文件");
        }
        if (isSensitive(real) || isCrossUserHome(real)) {
            log.warn("拒绝系统/敏感/跨用户产出路径：{}", real);
            throw invalid("产出文件位于系统/敏感目录或其他用户目录");
        }
        return real;
    }

    /** 绝对路径解析：显式拒绝 UNC/网络共享，避免触碰远端文件系统。 */
    private Path parseAbsolute(String raw, String label) {
        String trimmed = raw.trim();
        if (trimmed.startsWith("\\\\") || trimmed.startsWith("//")) {
            throw invalid("不支持 UNC/网络路径作为" + label);
        }
        Path path;
        try {
            path = Paths.get(trimmed);
        } catch (InvalidPathException e) {
            throw invalid(label + "非法");
        }
        if (!path.isAbsolute()) {
            throw invalid(label + "必须是绝对路径");
        }
        return path.normalize();
    }

    /**
     * 逐段检查 symlink/junction：比较每一级 lexical 路径与 realpath。
     *
     * <p>Windows junction 不是 {@link Files#isSymbolicLink(Path)}，但 realpath 会解析到目标，
     * 因此「lexical != real」能覆盖 symlink 与 junction/reparse point。</p>
     */
    private void assertNoLinks(Path lexical) {
        Path current = lexical.getRoot();
        if (current == null) {
            throw invalid("路径缺少根");
        }
        for (Path part : lexical) {
            current = current.resolve(part);
            if (Files.isSymbolicLink(current)) {
                throw invalid("路径包含符号链接，已拒绝");
            }
            try {
                Path realSegment = current.toRealPath();
                if (!current.toAbsolutePath().normalize().equals(realSegment)) {
                    throw invalid("路径包含符号链接/junction（解析到其他位置），已拒绝");
                }
            } catch (IOException e) {
                throw invalid("路径不可访问");
            }
        }
    }

    private List<Path> outputRootsFor(String taskWorkspaceRaw, boolean strict) {
        List<Path> roots = new ArrayList<>();
        if (taskWorkspaceRaw != null && !taskWorkspaceRaw.isBlank()) {
            try {
                roots.add(Paths.get(normalizeWorkspace(taskWorkspaceRaw)));
            } catch (BusinessException e) {
                if (strict) {
                    throw e;
                }
            }
        }
        roots.addAll(outputAllowedRoots);
        return roots;
    }

    private boolean isWithinAny(Path real, List<Path> roots) {
        for (Path root : roots) {
            if (real.startsWith(root)) {
                return true;
            }
        }
        return false;
    }

    /** 系统/敏感目录：拒绝自身及其子树。 */
    private boolean isSensitive(Path real) {
        if (real.getParent() == null) {
            return true;
        }
        if (real.equals(userHome)) {
            return true;
        }
        for (Path root : sensitiveRoots) {
            if (real.equals(root) || real.startsWith(root)) {
                return true;
            }
        }
        return false;
    }

    /**
     * 跨用户主目录：当前用户 home 的父目录下、但不属于当前用户 home 的路径一律拒绝。
     *
     * <p>只在父目录形如 {@code Users}/{@code home} 时生效，避免容器内 home=/root 时
     * 把整个文件系统都判成「其他用户」。</p>
     */
    private boolean isCrossUserHome(Path real) {
        Path parent = userHome.getParent();
        if (parent == null || parent.getFileName() == null) {
            return false;
        }
        String parentName = parent.getFileName().toString().toLowerCase(Locale.ROOT);
        if (!"users".equals(parentName) && !"home".equals(parentName)) {
            return false;
        }
        return real.startsWith(parent) && !real.startsWith(userHome);
    }

    private static List<Path> collectSensitiveRoots() {
        List<Path> roots = new ArrayList<>();
        addIfPresent(roots, System.getenv("SystemRoot"));
        addIfPresent(roots, System.getenv("windir"));
        addIfPresent(roots, System.getenv("ProgramFiles"));
        addIfPresent(roots, System.getenv("ProgramFiles(x86)"));
        addIfPresent(roots, System.getenv("ProgramData"));
        for (String unix : List.of("/etc", "/proc", "/sys", "/dev", "/bin", "/sbin", "/boot", "/root")) {
            addIfPresent(roots, unix);
        }
        // 整盘挂载后的 Windows 系统目录（容器内 JVM 没有 SystemRoot 环境变量，
        // 但 C:/ 已挂到 /host/c；存在时一并拒绝，避免误选系统目录作为工作区）。
        for (String mountedWindows : List.of(
                "/host/c/Windows",
                "/host/c/Program Files",
                "/host/c/Program Files (x86)",
                "/host/c/ProgramData",
                "/host/c/System Volume Information",
                "/host/c/$Recycle.Bin")) {
            addIfPresent(roots, mountedWindows);
        }
        return List.copyOf(roots);
    }

    private static void addIfPresent(List<Path> roots, String raw) {
        if (raw == null || raw.isBlank()) {
            return;
        }
        try {
            Path path = Paths.get(raw);
            if (path.isAbsolute() && Files.isDirectory(path)) {
                Path real = path.toRealPath();
                if (!roots.contains(real)) {
                    roots.add(real);
                }
            }
        } catch (IOException | InvalidPathException e) {
            log.debug("忽略不可用的敏感根配置：{}", raw);
        }
    }

    private static List<Path> canonicalizeRoots(List<String> rawRoots) {
        List<Path> roots = new ArrayList<>();
        if (rawRoots == null) {
            return roots;
        }
        for (String raw : rawRoots) {
            if (raw == null || raw.isBlank()) {
                continue;
            }
            try {
                Path path = Paths.get(raw.trim());
                if (!path.isAbsolute()) {
                    log.warn("忽略非绝对路径的允许根配置：{}", raw);
                    continue;
                }
                if (!Files.isDirectory(path)) {
                    log.warn("忽略不存在/非目录的允许根配置：{}", raw);
                    continue;
                }
                Path real = path.toRealPath();
                if (!roots.contains(real)) {
                    roots.add(real);
                }
            } catch (IOException | InvalidPathException e) {
                log.warn("忽略非法的允许根配置：{}", raw);
            }
        }
        return List.copyOf(roots);
    }

    private static List<String> parseRootTokens(String raw) {
        List<String> tokens = new ArrayList<>();
        if (raw == null || raw.isBlank()) {
            return tokens;
        }
        for (String token : raw.split("[;,\\r\\n]")) {
            String trimmed = token.trim();
            if (!trimmed.isEmpty()) {
                tokens.add(trimmed);
            }
        }
        return tokens;
    }

    private static BusinessException invalid(String message) {
        return new BusinessException(ResultCode.PARAM_INVALID, message);
    }
}