/* 统一确认弹窗：直接使用 antdv 静态 Modal.confirm（样式不继承 ConfigProvider 主题，可接受） */
import { Modal } from 'ant-design-vue'

/**
 * 确认弹窗，返回 Promise<boolean>：true=用户点了确认，false=取消。
 * @param {{ title?: string, content?: string, okText?: string, cancelText?: string, danger?: boolean }} options
 */
export function confirmAction(options = {}) {
  const { title = '确认操作', content = '', okText = '确认', cancelText = '取消', danger = false } = options
  return new Promise((resolve) => {
    Modal.confirm({
      title,
      content,
      okText,
      cancelText,
      okButtonProps: danger ? { danger: true } : undefined,
      onOk: () => resolve(true),
      onCancel: () => resolve(false)
    })
  })
}

/** 危险操作确认（确认按钮红色） */
export function confirmDanger(title, content) {
  return confirmAction({ title, content, okText: '确认', cancelText: '取消', danger: true })
}
