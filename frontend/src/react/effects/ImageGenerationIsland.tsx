import { useEffect, useRef } from 'react'
import { ImageGeneration, type ImageGenerationHandle } from 'img-fx'

/**
 * img-fx 的 React 岛内容。
 *
 * 真实状态驱动：有图片 URL 时 reveal 并保持；生成中时隐藏回 shader。
 * 尺寸由 Vue 宿主测量后传入，避免 100% 高度在 img-fx 内部量成 0。
 */
export interface ImageGenerationIslandProps {
  src: string | null
  generating: boolean
  alt: string
  width: number
  height: number
  reducedMotion: boolean
}

export default function ImageGenerationIsland({
  src,
  generating,
  alt,
  width,
  height,
  reducedMotion
}: ImageGenerationIslandProps) {
  const ref = useRef<ImageGenerationHandle>(null)

  useEffect(() => {
    if (src) ref.current?.triggerReveal({ hold: 'manual' })
    else if (generating) ref.current?.triggerHide()
  }, [src, generating])

  return (
    <ImageGeneration
      ref={ref}
      preset="pixels-organic"
      images={src ? [src] : []}
      paused={reducedMotion && generating}
      role="img"
      aria-label={generating ? `正在生成 ${alt}` : alt}
      aria-busy={generating}
      style={{ borderRadius: 12, overflow: 'hidden' }}
    >
      <div
        style={{
          width,
          height,
          borderRadius: 12,
          background: 'var(--surface-2, #262626)'
        }}
      />
    </ImageGeneration>
  )
}