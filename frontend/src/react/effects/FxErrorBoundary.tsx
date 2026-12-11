import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  /** 子组件渲染/WebGL 初始化失败时通知 Vue 宿主降级 */
  onError: () => void
  children: ReactNode
}

interface State {
  failed: boolean
}

/**
 * 视觉岛错误边界：img-fx / metal-fx 在 WebGL 不可用或渲染异常时抛错，
 * 这里捕获后渲染空内容并通知宿主退回普通 DOM（img / pill）。
 * 只做降级，不吞掉业务状态：宿主拿到 onError 后自行切换回退视图。
 */
export default class FxErrorBoundary extends Component<Props, State> {
  state: State = { failed: false }

  static getDerivedStateFromError(): State {
    return { failed: true }
  }

  componentDidCatch(_error: unknown, _info: ErrorInfo): void {
    this.props.onError()
  }

  render(): ReactNode {
    return this.state.failed ? null : this.props.children
  }
}
