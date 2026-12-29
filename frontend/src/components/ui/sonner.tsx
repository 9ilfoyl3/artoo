import { Toaster as BeuiToaster } from '@/components/motion/animated-toast-stack'

function Toaster({ position = 'top-center' }: { position?: 'top-left' | 'top-center' | 'top-right' | 'bottom-left' | 'bottom-center' | 'bottom-right' }) {
  return (
    <BeuiToaster
      position={position}
      richColors
      closeButton
      labels={{ dismiss: '关闭通知', region: '通知' }}
    />
  )
}

export { Toaster }
