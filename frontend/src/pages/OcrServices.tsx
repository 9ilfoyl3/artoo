import { useEffect, useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Plus, Pencil, Trash2, Star, Shield, Zap, ScanText, Globe, Loader2, CheckCircle, XCircle, AlertTriangle, FileText, Image as ImageIcon } from 'lucide-react'
import { ocrConfigApi } from '@/lib/api'
import type { OCRConfigItem, OCRTestResult } from '@/lib/api'
import { useConfirm } from '@/lib/confirm-context'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { PasswordInput } from '@/components/ui/password-input'
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from '@/components/ui/select'
import { Label } from '@/components/ui/label'
import { Badge } from '@/components/ui/badge'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog'
import CardGridSkeleton from '@/components/skeletons/CardGridSkeleton'

interface OCRFormData {
  name: string
  provider_type: string
  api_url: string
  api_key: string
  timeout: string
  is_default: boolean
  is_fallback: boolean
}

const emptyForm: OCRFormData = {
  name: '',
  provider_type: '',
  api_url: '',
  api_key: '',
  timeout: '',
  is_default: false,
  is_fallback: false,
}

/** 输入形态的中文标签 */
const INPUT_KIND_LABEL: Record<string, string> = {
  image: '图片',
  pdf: 'PDF',
}

/** 真实链路测试结果展示：总体结论 + 各输入形态明细（含识别文本片段） */
function OcrTestResultPanel({ result }: { result: OCRTestResult }) {
  return (
    <div
      className={`p-2.5 rounded-lg text-xs ${result.success ? 'bg-green-50 text-green-700 border border-green-200' : 'bg-red-50 text-red-700 border border-red-200'}`}
    >
      <div className="flex items-start gap-1.5">
        {result.success ? (
          <CheckCircle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
        ) : (
          <XCircle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
        )}
        <span className="break-words">{result.message}</span>
      </div>

      {result.checks && result.checks.length > 0 && (
        <div className="mt-2 space-y-1.5">
          {result.checks.map((check) => (
            <div key={check.input_kind} className="pl-5">
              <div className="flex items-center gap-1.5">
                <span className="font-medium">{INPUT_KIND_LABEL[check.input_kind] ?? check.input_kind}</span>
                <span>{check.ok ? '识别成功' : '失败'}</span>
                {check.elapsed_ms != null && <span className="opacity-70">{Math.round(check.elapsed_ms)}ms</span>}
              </div>
              {check.text_preview && (
                <p className="mt-0.5 font-mono opacity-80 break-all">识别文本: {check.text_preview}</p>
              )}
              {check.error && <p className="mt-0.5 opacity-90 break-words">{check.error}</p>}
            </div>
          ))}
        </div>
      )}

      {result.elapsed_ms != null && (
        <p className="mt-1.5 opacity-70">总耗时: {Math.round(result.elapsed_ms)}ms</p>
      )}
    </div>
  )
}

function OcrServices() {
  const queryClient = useQueryClient()
  const confirm = useConfirm()
  const [testResults, setTestResults] = useState<Record<string, OCRTestResult>>({})
  const [testingIds, setTestingIds] = useState<Set<string>>(new Set())
  const [showDialog, setShowDialog] = useState(false)
  const [editingItem, setEditingItem] = useState<OCRConfigItem | null>(null)
  const [form, setForm] = useState<OCRFormData>(emptyForm)
  const [formError, setFormError] = useState<string | null>(null)
  const [dialogTestResult, setDialogTestResult] = useState<OCRTestResult | null>(null)
  const [dialogTesting, setDialogTesting] = useState(false)

  const { data: configs = [], isLoading } = useQuery({
    queryKey: ['ocr-configs'],
    queryFn: () => ocrConfigApi.list(),
  })

  // 服务类型元数据（能力说明 / 地址示例 / 推荐超时）由后端注册表提供
  const { data: providerTypes = [] } = useQuery({
    queryKey: ['ocr-provider-types'],
    queryFn: () => ocrConfigApi.providerTypes(),
    staleTime: Infinity,
  })

  const metaByType = new Map(providerTypes.map((m) => [m.provider_type, m]))
  const selectedMeta = metaByType.get(form.provider_type)

  // 新建时默认选中第一种类型，并带出其推荐超时
  useEffect(() => {
    if (!showDialog || editingItem || form.provider_type || providerTypes.length === 0) return
    const first = providerTypes[0]
    setForm((prev) => ({
      ...prev,
      provider_type: first.provider_type,
      timeout: String(first.recommended_timeout),
    }))
  }, [showDialog, editingItem, form.provider_type, providerTypes])

  // 超时留空时按所选类型的推荐值兜底
  function resolveTimeout(data: OCRFormData): number {
    const parsed = parseFloat(data.timeout)
    if (!Number.isNaN(parsed) && parsed > 0) return parsed
    return metaByType.get(data.provider_type)?.recommended_timeout ?? 60
  }

  // 切换服务类型时，把超时同步为该类型的推荐值（不同服务耗时量级差异很大）
  function handleProviderTypeChange(value: string) {
    const meta = metaByType.get(value)
    setForm((prev) => ({
      ...prev,
      provider_type: value,
      timeout: meta ? String(meta.recommended_timeout) : prev.timeout,
    }))
    setDialogTestResult(null)
  }

  const createMutation = useMutation({
    mutationFn: (data: OCRFormData) => {
      return ocrConfigApi.create({
        name: data.name,
        provider_type: data.provider_type,
        api_url: data.api_url,
        api_key: data.api_key || undefined,
        timeout: resolveTimeout(data),
        is_default: data.is_default,
        is_fallback: data.is_fallback,
      })
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['ocr-configs'] })
      closeDialog()
    },
    onError: (err: Error) => {
      setFormError(err.message)
    },
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: OCRFormData }) => {
      const payload: Record<string, unknown> = {
        name: data.name,
        provider_type: data.provider_type,
        api_url: data.api_url,
        timeout: resolveTimeout(data),
        is_default: data.is_default,
        is_fallback: data.is_fallback,
      }
      // api_key 留空表示不修改
      if (data.api_key) {
        payload.api_key = data.api_key
      }
      return ocrConfigApi.update(id, payload)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['ocr-configs'] })
      closeDialog()
    },
    onError: (err: Error) => {
      setFormError(err.message)
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => ocrConfigApi.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['ocr-configs'] })
      toast('OCR 服务已删除')
    },
    onError: (err: Error) => {
      toast(`删除失败: ${err.message}`)
    },
  })

  // 删除 OCR 服务（统一确认交互）
  async function handleDelete(config: OCRConfigItem) {
    const ok = await confirm({
      title: '删除 OCR 服务',
      description: <>确定要删除 OCR 服务「{config.name}」吗？此操作不可撤销。</>,
    })
    if (ok) deleteMutation.mutate(config.id)
  }

  function openCreate() {
    setEditingItem(null)
    setForm(emptyForm)
    setFormError(null)
    setDialogTestResult(null)
    setShowDialog(true)
  }

  function openEdit(item: OCRConfigItem) {
    setEditingItem(item)
    setForm({
      name: item.name,
      provider_type: item.provider_type,
      api_url: item.api_url,
      api_key: '',
      timeout: String(item.timeout),
      is_default: item.is_default,
      is_fallback: item.is_fallback,
    })
    setFormError(null)
    setDialogTestResult(null)
    setShowDialog(true)
  }

  function closeDialog() {
    setShowDialog(false)
    setEditingItem(null)
    setFormError(null)
    setDialogTestResult(null)
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setFormError(null)
    if (editingItem) {
      updateMutation.mutate({ id: editingItem.id, data: form })
    } else {
      createMutation.mutate(form)
    }
  }

  async function handleTestInDialog() {
    setDialogTesting(true)
    setDialogTestResult(null)
    try {
      let result: OCRTestResult
      if (editingItem && !form.api_key && editingItem.api_key_set) {
        result = await ocrConfigApi.testSaved(editingItem.id)
      } else {
        result = await ocrConfigApi.test({
          provider_type: form.provider_type,
          api_url: form.api_url,
          api_key: form.api_key || undefined,
          timeout: parseFloat(form.timeout) || selectedMeta?.recommended_timeout || 60,
        })
      }
      setDialogTestResult(result)
    } catch {
      setDialogTestResult({ success: false, message: '请求失败', elapsed_ms: null })
    } finally {
      setDialogTesting(false)
    }
  }

  async function handleTest(id: string) {
    setTestingIds((prev) => new Set(prev).add(id))
    try {
      const result = await ocrConfigApi.testSaved(id)
      setTestResults((prev) => ({ ...prev, [id]: result }))
    } catch {
      setTestResults((prev) => ({ ...prev, [id]: { success: false, message: '请求失败', elapsed_ms: null } }))
    } finally {
      setTestingIds((prev) => {
        const next = new Set(prev)
        next.delete(id)
        return next
      })
    }
  }

  return (
    <div>
      {/* 页面头部 */}
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">OCR 服务管理</h1>
          <p className="text-muted-foreground text-sm mt-1">配置远程 OCR 服务（VL / PaddleOCR / MinerU），支持默认 + 备用自动切换</p>
        </div>
        <Button onClick={openCreate} className="gap-2 cursor-pointer">
          <Plus className="h-4 w-4" />
          添加服务
        </Button>
      </div>

      {/* 服务列表 */}
      {isLoading ? (
        <CardGridSkeleton count={3} />
      ) : configs.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-20">
          <div className="w-16 h-16 rounded-2xl bg-muted/60 flex items-center justify-center mb-4">
            <ScanText className="h-8 w-8 text-muted-foreground/60" />
          </div>
          <p className="text-muted-foreground mb-4">暂无 OCR 服务配置，添加一个开始吧</p>
          <Button onClick={openCreate} variant="outline" className="gap-2 cursor-pointer">
            <Plus className="h-4 w-4" />
            添加服务
          </Button>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 animate-in fade-in-0 duration-500">
          {configs.map((config) => (
            <div
              key={config.id}
              className="group relative rounded-xl border border-border bg-card p-5 transition-all duration-200 hover:shadow-lg hover:border-primary/20 hover:-translate-y-0.5"
            >
              {/* 默认/Fallback 标记 */}
              {config.is_default && (
                <div className="absolute top-4 right-4">
                  <Star className="h-4 w-4 text-yellow-500 fill-yellow-500" />
                </div>
              )}
              {config.is_fallback && (
                <div className="absolute top-4 right-4">
                  <Shield className="h-4 w-4 text-blue-500" />
                </div>
              )}

              {/* 类型图标 */}
              <div className="w-10 h-10 rounded-lg bg-primary/8 flex items-center justify-center mb-3">
                <Globe className="h-5 w-5 text-primary" />
              </div>

              {/* 名称 + Provider Type */}
              <div className="flex items-center gap-2 mb-3 flex-wrap">
                <h3 className="font-semibold text-base truncate">{config.name}</h3>
                {config.provider_type_valid ? (
                  <Badge variant="outline" className="text-xs bg-primary/5 text-primary border-primary/20 shrink-0">
                    {metaByType.get(config.provider_type)?.label ?? config.provider_type}
                  </Badge>
                ) : (
                  <Badge variant="outline" className="text-xs bg-red-50 text-red-700 border-red-200 shrink-0 gap-1">
                    <AlertTriangle className="h-3 w-3" />
                    类型已失效
                  </Badge>
                )}
              </div>

              {/* 能力标签 */}
              {config.provider_type_valid && metaByType.get(config.provider_type) && (
                <div className="flex items-center gap-1.5 mb-3 flex-wrap">
                  <Badge variant="outline" className="text-xs gap-1 text-muted-foreground">
                    {metaByType.get(config.provider_type)!.accepts_pdf ? <FileText className="h-3 w-3" /> : <ImageIcon className="h-3 w-3" />}
                    {metaByType.get(config.provider_type)!.accepts_pdf ? '直接支持 PDF' : '仅图片（PDF 按页渲染）'}
                  </Badge>
                  {metaByType.get(config.provider_type)!.outputs_markdown && (
                    <Badge variant="outline" className="text-xs text-muted-foreground">保留版面 Markdown</Badge>
                  )}
                </div>
              )}

              {/* 详细信息 */}
              <div className="space-y-1.5 text-sm text-muted-foreground mb-4">
                <p className="truncate">
                  <span className="text-foreground/60">地址:</span> {config.api_url}
                </p>
                <p>
                  <span className="text-foreground/60">密钥:</span> {config.api_key_set ? '已设置' : '未设置'}
                </p>
                <p>
                  <span className="text-foreground/60">超时:</span> {config.timeout}s
                </p>
              </div>

              {/* 失效类型提示：运行时会被跳过，必须重建 */}
              {!config.provider_type_valid && (
                <div className="mb-4 p-2.5 rounded-lg text-xs bg-red-50 text-red-700 border border-red-200">
                  该配置的服务类型 <code className="font-mono">{config.provider_type}</code> 已不再支持，
                  运行时会被跳过。请删除后按新类型重新创建。
                </div>
              )}

              {/* 操作按钮 */}
              <div className="flex items-center gap-1 pt-3 border-t border-border/60">
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 text-xs gap-1 cursor-pointer"
                  onClick={() => handleTest(config.id)}
                  disabled={testingIds.has(config.id)}
                >
                  {testingIds.has(config.id) ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Zap className="h-3.5 w-3.5" />
                  )}
                  {testingIds.has(config.id) ? '测试中' : '测试'}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 text-xs gap-1 cursor-pointer"
                  onClick={() => openEdit(config)}
                >
                  <Pencil className="h-3.5 w-3.5" />
                  编辑
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 text-xs gap-1 text-destructive hover:text-destructive cursor-pointer"
                  onClick={() => handleDelete(config)}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  删除
                </Button>
              </div>

              {/* 测试结果 */}
              {testResults[config.id] && (
                <div className="mt-3">
                  <OcrTestResultPanel result={testResults[config.id]} />
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* 创建/编辑对话框 */}
      <Dialog open={showDialog} onOpenChange={closeDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{editingItem ? '编辑 OCR 服务' : '添加 OCR 服务'}</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <Label>名称</Label>
              <Input
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="如：TextIn OCR"
                className="mt-1.5"
                required
              />
            </div>
            <div>
              <Label>服务类型</Label>
              <Select value={form.provider_type} onValueChange={handleProviderTypeChange}>
                <SelectTrigger className="mt-1.5">
                  <SelectValue placeholder="选择服务类型" />
                </SelectTrigger>
                <SelectContent>
                  {providerTypes.map((meta) => (
                    <SelectItem key={meta.provider_type} value={meta.provider_type}>
                      {meta.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label>API 地址</Label>
              <Input
                value={form.api_url}
                onChange={(e) => setForm({ ...form, api_url: e.target.value })}
                placeholder={selectedMeta ? `如：${selectedMeta.api_url_example}` : '请先选择服务类型'}
                className="mt-1.5"
                required
              />
              <p className="text-xs text-muted-foreground mt-1.5">
                {selectedMeta?.api_url_hint ?? '需填写完整的识别接口路径，不是服务根地址'}
              </p>
            </div>
            <div>
              <Label>API Key</Label>
              <PasswordInput
                value={form.api_key}
                onChange={(e) => setForm({ ...form, api_key: e.target.value })}
                placeholder={editingItem ? '留空保持不变' : '输入 API 密钥（可选）'}
                className="mt-1.5"
              />
            </div>
            <div>
              <Label>超时时间（秒）</Label>
              <Input
                type="number"
                value={form.timeout}
                onChange={(e) => setForm({ ...form, timeout: e.target.value })}
                placeholder={selectedMeta ? String(selectedMeta.recommended_timeout) : '60'}
                min={1}
                max={900}
                className="mt-1.5"
              />
              {selectedMeta && (
                <p className="text-xs text-muted-foreground mt-1.5">
                  该类型推荐 {selectedMeta.recommended_timeout} 秒，多页扫描件耗时较长时请适当放大（上限 900）
                </p>
              )}
            </div>
            <div className="flex items-center gap-2">
              <input
                type="checkbox"
                id="ocr_is_default"
                checked={form.is_default}
                onChange={(e) => setForm({ ...form, is_default: e.target.checked })}
                className="rounded border-border"
              />
              <Label htmlFor="ocr_is_default" className="text-sm font-normal cursor-pointer">设为默认服务</Label>
            </div>
            <div className="flex items-center gap-2">
              <input
                type="checkbox"
                id="ocr_is_fallback"
                checked={form.is_fallback}
                onChange={(e) => setForm({ ...form, is_fallback: e.target.checked })}
                className="rounded border-border"
              />
              <Label htmlFor="ocr_is_fallback" className="text-sm font-normal cursor-pointer">设为备用服务</Label>
            </div>

            {/* 对话框内测试结果（真实链路：上传样张 → 识别 → 契约校验） */}
            {dialogTestResult && <OcrTestResultPanel result={dialogTestResult} />}

            {/* 表单错误提示 */}
            {formError && (
              <div className="p-2.5 rounded-lg text-xs bg-red-50 text-red-700 border border-red-200">
                <div className="flex items-center gap-1.5">
                  <XCircle className="h-3.5 w-3.5" />
                  <span>{formError}</span>
                </div>
              </div>
            )}

            <DialogFooter>
              <Button type="button" variant="outline" onClick={handleTestInDialog} disabled={dialogTesting || !form.api_url} className="cursor-pointer">
                <Zap className="h-4 w-4" />
                {dialogTesting ? '测试中...' : '测试连接'}
              </Button>
              <Button type="button" variant="outline" onClick={closeDialog} className="cursor-pointer">取消</Button>
              <Button type="submit" disabled={createMutation.isPending || updateMutation.isPending} className="cursor-pointer">
                {createMutation.isPending || updateMutation.isPending ? '提交中...' : editingItem ? '保存' : '创建'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  )
}

export default OcrServices
