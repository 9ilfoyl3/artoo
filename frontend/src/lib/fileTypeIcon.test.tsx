import { describe, expect, it } from 'vitest'
import { render } from '@testing-library/react'
import {
  PiFileAudioFill,
  PiFileImageFill,
  PiFilePdfFill,
  PiFileZipFill,
  PiMicrosoftExcelLogoFill,
  PiMicrosoftPowerpointLogoFill,
  PiMicrosoftWordLogoFill,
} from 'react-icons/pi'
import { FileTypeIcon, getFileTypeVisual } from './fileTypeIcon'

describe('getFileTypeVisual', () => {
  it('maps the three Office formats to the Microsoft logo icons with brand colors', () => {
    const word = getFileTypeVisual('判决书.docx')
    expect(word.Icon).toBe(PiMicrosoftWordLogoFill)
    expect(word.colorClassName).toContain('#2b579a')

    const excel = getFileTypeVisual('明细.xlsx')
    expect(excel.Icon).toBe(PiMicrosoftExcelLogoFill)
    expect(excel.colorClassName).toContain('#217346')

    const powerpoint = getFileTypeVisual('汇报.pptx')
    expect(powerpoint.Icon).toBe(PiMicrosoftPowerpointLogoFill)
    expect(powerpoint.colorClassName).toContain('#c43e1c')
  })

  it('maps PDF, images, archives and audio to dedicated icons and colors', () => {
    expect(getFileTypeVisual('报告.pdf').Icon).toBe(PiFilePdfFill)
    expect(getFileTypeVisual('scan.PNG').Icon).toBe(PiFileImageFill)
    expect(getFileTypeVisual('bundle.zip').Icon).toBe(PiFileZipFill)
    expect(getFileTypeVisual('record.mp3').Icon).toBe(PiFileAudioFill)
  })

  it('falls back to MIME type when the filename has no extension and to a generic file otherwise', () => {
    expect(getFileTypeVisual('README', 'image/png').Icon).toBe(PiFileImageFill)
    expect(getFileTypeVisual('artifact.bin').Icon).toBeDefined()
    expect(getFileTypeVisual('artifact.bin').label).toBe('文件')
  })
})

describe('FileTypeIcon', () => {
  it('renders the mapped icon with the type color', () => {
    render(<FileTypeIcon fileName="report.xlsx" />)
    const icon = document.querySelector('[data-file-type="Excel"]')
    expect(icon).not.toBeNull()
    expect(icon?.getAttribute('class')).toContain('#217346')
  })
})
