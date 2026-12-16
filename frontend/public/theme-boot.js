/* 首屏防闪：挂载前先按本地主题设置 <html data-theme>（默认深色）。
 *
 * 独立文件而非 index.html 内联脚本：桌面端与容器部署启用严格 CSP
 * （script-src 'self'），内联脚本会被浏览器直接拦截。
 */
try {
  var t = localStorage.getItem('verbot-theme')
  if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t
} catch (e) {
  /* localStorage 不可用时保持默认深色 */
}
