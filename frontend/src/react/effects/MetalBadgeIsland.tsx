import { MetalBadge } from 'metal-fx'
import FxErrorBoundary from './FxErrorBoundary'

/**
 * MetalBadge 的 React 岛内容。
 *
 * 只用于「当前项目」「Pro」这类短徽标；金属材质共享同页色系，
 * 不在同一屏并列多个 metal 元素。WebGL2 不可用时由 FxErrorBoundary
 * 通知宿主退回普通 pill。
 */
export interface MetalBadgeIslandProps {
  text: string
  onError: () => void
}

export default function MetalBadgeIsland({ text, onError }: MetalBadgeIslandProps) {
  return (
    <FxErrorBoundary onError={onError}>
      <MetalBadge>{text}</MetalBadge>
    </FxErrorBoundary>
  )
}