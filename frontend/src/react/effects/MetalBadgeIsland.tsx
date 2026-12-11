import { MetalBadge } from 'metal-fx'

/**
 * MetalBadge 的 React 岛内容。
 *
 * 只用于「当前项目」「Pro」这类短徽标；金属材质共享同页色系，
 * 不在同一屏并列多个 metal 元素。
 */
export interface MetalBadgeIslandProps {
  text: string
}

export default function MetalBadgeIsland({ text }: MetalBadgeIslandProps) {
  return <MetalBadge>{text}</MetalBadge>
}