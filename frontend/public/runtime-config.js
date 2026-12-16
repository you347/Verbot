/* 运行时端口配置（占位）。
 *
 * 安装版：桌面壳内嵌静态服务会在请求 /runtime-config.js 时动态返回
 *   window.__VERBOT_CONFIG__ = { apiBase, pyBase, wsUrl }
 * （端口由启动器按冲突情况选择，见 launcher/start.ps1）。
 * 开发环境：本文件原样提供，值为 null，前端回退到 VITE_* 或默认地址。
 */
window.__VERBOT_CONFIG__ = window.__VERBOT_CONFIG__ || null
