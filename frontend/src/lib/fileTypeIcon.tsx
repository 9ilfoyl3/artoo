import type { SVGProps } from 'react'
import type { IconType } from 'react-icons'
import {
  PiFileAudioFill,
  PiFileCodeFill,
  PiFileCssFill,
  PiFileCsvFill,
  PiFileDocFill,
  PiFileFill,
  PiFileHtmlFill,
  PiFileImageFill,
  PiFileJsFill,
  PiFileMdFill,
  PiFilePdfFill,
  PiFilePptFill,
  PiFileSqlFill,
  PiFileTextFill,
  PiFileTsFill,
  PiFileVideoFill,
  PiFileXlsFill,
  PiFileZipFill,
  PiMicrosoftExcelLogoFill,
  PiMicrosoftPowerpointLogoFill,
  PiMicrosoftWordLogoFill,
} from 'react-icons/pi'
import { cn } from '@/lib/utils'

export interface FileTypeVisual {
  Icon: IconType
  /** Tailwind text-color classes for the brand color in light and dark themes. */
  colorClassName: string
  /** Short type label, useful for debugging and accessible descriptions. */
  label: string
}

const FILE_COLORS = {
  word: 'text-[#2b579a] dark:text-[#6c9ce6]',
  excel: 'text-[#217346] dark:text-[#4caf7a]',
  powerpoint: 'text-[#c43e1c] dark:text-[#f07a5a]',
  pdf: 'text-[#dc2626] dark:text-[#f87171]',
  image: 'text-[#7c3aed] dark:text-[#a78bfa]',
  archive: 'text-[#d97706] dark:text-[#fbbf24]',
  csv: 'text-[#16a34a] dark:text-[#4ade80]',
  text: 'text-[#6b7280] dark:text-[#9ca3af]',
  code: 'text-[#4f46e5] dark:text-[#818cf8]',
  audio: 'text-[#db2777] dark:text-[#f472b6]',
  video: 'text-[#9333ea] dark:text-[#c084fc]',
  generic: 'text-[#6b7280] dark:text-[#9ca3af]',
} as const

function extensionOf(fileName?: string | null): string {
  if (!fileName) return ''
  const base = fileName.split(/[\\/]/).pop() ?? fileName
  const dot = base.lastIndexOf('.')
  return dot > 0 ? base.slice(dot + 1).toLowerCase() : ''
}

const WORD_EXTENSIONS = new Set(['doc', 'docx', 'docm', 'dot', 'dotx', 'dotm', 'rtf'])
const EXCEL_EXTENSIONS = new Set(['xls', 'xlsx', 'xlsm', 'xlsb', 'xlt', 'xltx', 'xltm'])
const POWERPOINT_EXTENSIONS = new Set(['ppt', 'pptx', 'pptm', 'pps', 'ppsx', 'pot', 'potx', 'potm'])
const IMAGE_EXTENSIONS = new Set([
  'png',
  'jpg',
  'jpeg',
  'gif',
  'webp',
  'bmp',
  'svg',
  'ico',
  'tif',
  'tiff',
  'heic',
  'avif',
])
const ARCHIVE_EXTENSIONS = new Set(['zip', 'rar', '7z', 'tar', 'gz', 'tgz', 'bz2', 'xz'])
const CODE_EXTENSIONS = new Set([
  'json',
  'yaml',
  'yml',
  'xml',
  'toml',
  'py',
  'java',
  'go',
  'rs',
  'c',
  'cc',
  'cpp',
  'h',
  'hpp',
  'rb',
  'php',
  'sh',
  'bash',
  'zsh',
])
const AUDIO_EXTENSIONS = new Set(['mp3', 'wav', 'm4a', 'flac', 'ogg', 'aac', 'opus'])
const VIDEO_EXTENSIONS = new Set(['mp4', 'mov', 'webm', 'avi', 'mkv', 'm4v'])

export function getFileTypeVisual(
  fileName?: string | null,
  mimeType?: string | null,
): FileTypeVisual {
  const ext = extensionOf(fileName)
  const mime = (mimeType ?? '').toLowerCase()

  if (
    WORD_EXTENSIONS.has(ext) ||
    mime.includes('wordprocessingml') ||
    mime === 'application/msword'
  ) {
    return { Icon: PiMicrosoftWordLogoFill, colorClassName: FILE_COLORS.word, label: 'Word' }
  }
  if (
    EXCEL_EXTENSIONS.has(ext) ||
    mime.includes('spreadsheetml') ||
    mime.includes('ms-excel')
  ) {
    return { Icon: PiMicrosoftExcelLogoFill, colorClassName: FILE_COLORS.excel, label: 'Excel' }
  }
  if (
    POWERPOINT_EXTENSIONS.has(ext) ||
    mime.includes('presentationml') ||
    mime.includes('ms-powerpoint')
  ) {
    return {
      Icon: PiMicrosoftPowerpointLogoFill,
      colorClassName: FILE_COLORS.powerpoint,
      label: 'PowerPoint',
    }
  }
  if (ext === 'pdf' || mime === 'application/pdf') {
    return { Icon: PiFilePdfFill, colorClassName: FILE_COLORS.pdf, label: 'PDF' }
  }
  if (IMAGE_EXTENSIONS.has(ext) || mime.startsWith('image/')) {
    return { Icon: PiFileImageFill, colorClassName: FILE_COLORS.image, label: '图片' }
  }
  if (
    ARCHIVE_EXTENSIONS.has(ext) ||
    mime.includes('zip') ||
    mime.includes('compressed') ||
    mime.includes('x-tar')
  ) {
    return { Icon: PiFileZipFill, colorClassName: FILE_COLORS.archive, label: '压缩包' }
  }
  if (ext === 'csv' || mime === 'text/csv') {
    return { Icon: PiFileCsvFill, colorClassName: FILE_COLORS.csv, label: 'CSV' }
  }
  if (ext === 'odt') {
    return { Icon: PiFileDocFill, colorClassName: FILE_COLORS.word, label: '文档' }
  }
  if (ext === 'ods') {
    return { Icon: PiFileXlsFill, colorClassName: FILE_COLORS.excel, label: '表格' }
  }
  if (ext === 'odp') {
    return { Icon: PiFilePptFill, colorClassName: FILE_COLORS.powerpoint, label: '演示文稿' }
  }
  if (ext === 'md' || ext === 'markdown') {
    return { Icon: PiFileMdFill, colorClassName: FILE_COLORS.text, label: 'Markdown' }
  }
  if (ext === 'html' || ext === 'htm') {
    return { Icon: PiFileHtmlFill, colorClassName: FILE_COLORS.code, label: 'HTML' }
  }
  if (ext === 'css' || ext === 'scss' || ext === 'sass' || ext === 'less') {
    return { Icon: PiFileCssFill, colorClassName: FILE_COLORS.code, label: 'CSS' }
  }
  if (ext === 'js' || ext === 'jsx' || ext === 'mjs' || ext === 'cjs') {
    return { Icon: PiFileJsFill, colorClassName: FILE_COLORS.code, label: 'JavaScript' }
  }
  if (ext === 'ts' || ext === 'tsx') {
    return { Icon: PiFileTsFill, colorClassName: FILE_COLORS.code, label: 'TypeScript' }
  }
  if (ext === 'sql') {
    return { Icon: PiFileSqlFill, colorClassName: FILE_COLORS.code, label: 'SQL' }
  }
  if (CODE_EXTENSIONS.has(ext)) {
    return { Icon: PiFileCodeFill, colorClassName: FILE_COLORS.code, label: '代码' }
  }
  if (ext === 'txt' || ext === 'log' || ext === 'text' || mime.startsWith('text/')) {
    return { Icon: PiFileTextFill, colorClassName: FILE_COLORS.text, label: '文本' }
  }
  if (AUDIO_EXTENSIONS.has(ext) || mime.startsWith('audio/')) {
    return { Icon: PiFileAudioFill, colorClassName: FILE_COLORS.audio, label: '音频' }
  }
  if (VIDEO_EXTENSIONS.has(ext) || mime.startsWith('video/')) {
    return { Icon: PiFileVideoFill, colorClassName: FILE_COLORS.video, label: '视频' }
  }
  return { Icon: PiFileFill, colorClassName: FILE_COLORS.generic, label: '文件' }
}

export interface FileTypeIconProps extends Omit<SVGProps<SVGSVGElement>, 'name'> {
  fileName?: string | null
  mimeType?: string | null
}

/** Unified file-type icon: Phosphor file/brand logos with type-specific colors. */
export function FileTypeIcon({ fileName, mimeType, className, ...props }: FileTypeIconProps) {
  const { Icon, colorClassName, label } = getFileTypeVisual(fileName, mimeType)
  return (
    <Icon
      aria-hidden="true"
      data-file-type={label}
      className={cn('shrink-0', colorClassName, className)}
      {...props}
    />
  )
}
