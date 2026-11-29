package probe;

import org.springframework.boot.SpringBootConfiguration;
import org.springframework.boot.autoconfigure.EnableAutoConfiguration;
import org.springframework.boot.jdbc.autoconfigure.DataSourceAutoConfiguration;

/**
 * H2-02 测试专用探针应用（<b>仅 test 源码</b>，不进入产物）。
 *
 * <p>目的：在一个**最小上下文**里真实启动内嵌 Tomcat，验证 actuator 端点的暴露行为
 * （health 可达、prometheus 默认不可达、显式开启后可达）。</p>
 *
 * <p>刻意放在 {@code com.verbot} 之外且**不组件扫描**：不实例化业务 Bean、不连 DB/Redis，
 * 避免单元测试依赖宿主服务；排除 {@link DataSourceAutoConfiguration} 是因为本模块带 JDBC
 * 驱动，没有数据源配置时自动配置会直接启动失败（与业务无关）。</p>
 */
@SpringBootConfiguration
@EnableAutoConfiguration(exclude = DataSourceAutoConfiguration.class)
public class ActuatorProbeApplication {

    /** 手动验收用入口：{@code java -cp ... probe.ActuatorProbeApplication --server.port=0}。 */
    public static void main(String[] args) {
        org.springframework.boot.SpringApplication.run(ActuatorProbeApplication.class, args);
    }
}
