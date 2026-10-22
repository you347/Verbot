package com.verbot.output.service;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;

/**
 * 产出文件版本快照。
 *
 * <p><b>为什么需要它</b>：{@code outputs} 表存的是"文件路径"，不是文件内容。
 * Agent 在用户自己的文件系统里就地改写同一个文件时，旧版本记录仍指向同一路径 ——
 * 也就是说，历史版本在磁盘上已经被覆盖，`readContent` 读两次拿到的是同一份字节。
 * 没有快照，"产出对比"永远只能得出"完全一致"这个假结论。</p>
 *
 * <p><b>边界</b>：只在**登记产出时**复制一份，且只对可读、未超上限的普通文件生效。
 * 快照失败不阻断回调（记 warn）—— 登记产出是主流程，快照是增强。</p>
 *
 * <p><b>不是备份</b>：快照用于版本对比，随产出记录软删除不清理；不做校验和与去重。</p>
 */
@Component
public class OutputSnapshotStore {

    private static final Logger log = LoggerFactory.getLogger(OutputSnapshotStore.class);

    /** 快照上限，与 readContent 的读取上限保持一致（超过则没有对比价值）。 */
    private static final long MAX_SNAPSHOT_BYTES = 512L * 1024;

    private final Path snapshotDir;

    public OutputSnapshotStore(
            @Value("${verbot.output.snapshot-dir:${user.dir}/output/versions}") String snapshotDir) {
        this.snapshotDir = Paths.get(snapshotDir).toAbsolutePath().normalize();
        log.info("产出快照目录：{}", this.snapshotDir);
    }

    /** 快照文件路径（按产出 ID 唯一，与文件名无关，避免中文/重名问题）。 */
    public Path pathOf(long outputId) {
        return snapshotDir.resolve(outputId + ".snap");
    }

    /** 快照是否存在。 */
    public boolean exists(long outputId) {
        return Files.isRegularFile(pathOf(outputId));
    }

    /**
     * 复制一份快照。
     *
     * @param outputId  产出 ID（快照以它命名）
     * @param sourceRaw 源文件绝对路径（来自 Python 回调）
     * @return 是否成功写入
     */
    public boolean save(long outputId, String sourceRaw) {
        if (sourceRaw == null || sourceRaw.isBlank()) {
            return false;
        }
        try {
            Path source = Paths.get(sourceRaw);
            if (!source.isAbsolute() || !Files.isRegularFile(source)) {
                log.warn("产出快照跳过：源文件不可用 output_id={} path={}", outputId, sourceRaw);
                return false;
            }
            long size = Files.size(source);
            if (size > MAX_SNAPSHOT_BYTES) {
                log.info("产出快照跳过：文件超过 {} 字节 output_id={} size={}",
                        MAX_SNAPSHOT_BYTES, outputId, size);
                return false;
            }
            Files.createDirectories(snapshotDir);
            Files.copy(source, pathOf(outputId), StandardCopyOption.REPLACE_EXISTING);
            return true;
        } catch (IOException | RuntimeException ex) {
            // 快照是增强，失败不能让产出登记整体失败
            log.warn("产出快照写入失败 output_id={} path={}", outputId, sourceRaw, ex);
            return false;
        }
    }
}
