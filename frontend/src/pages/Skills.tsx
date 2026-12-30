import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from '@/components/motion/animated-toast-stack'
import { Download, Link2, Plus, Pencil, Trash2, Search, Sparkles, XCircle, Wand2, Loader2 } from 'lucide-react'
import { skillsApi } from '@/lib/api'
import type { CustomSkillItem, SkillImportBatchResult, SkillImportPreview } from '@/lib/api'
import { useConfirm } from '@/lib/confirm-context'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Label } from '@/components/ui/label'
import { Badge } from '@/components/ui/badge'
import { Switch } from '@/components/ui/switch'
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog'
import CardGridSkeleton from '@/components/skeletons/CardGridSkeleton'

interface SkillFormData {
  name: string
  slug: string
  description: string
  instructions: string
  enabled: boolean
  disableModelInvocation: boolean
}

const emptyForm: SkillFormData = {
  name: '',
  slug: '',
  description: '',
  instructions: '',
  enabled: true,
  disableModelInvocation: false,
}

function Skills() {
  const queryClient = useQueryClient()
  const confirm = useConfirm()
  const [showDialog, setShowDialog] = useState(false)
  const [showImportDialog, setShowImportDialog] = useState(false)
  const [importUrl, setImportUrl] = useState('')
  const [importError, setImportError] = useState<string | null>(null)
  const [importPreview, setImportPreview] = useState<SkillImportPreview | null>(null)
  const [selectedImportPaths, setSelectedImportPaths] = useState<string[]>([])
  const [importResult, setImportResult] = useState<SkillImportBatchResult | null>(null)
  const [searchQuery, setSearchQuery] = useState('')
  const [editingItem, setEditingItem] = useState<CustomSkillItem | null>(null)
  const [form, setForm] = useState<SkillFormData>(emptyForm)
  const [formError, setFormError] = useState<string | null>(null)
  // AI 生成：用户用一句话描述想要的技能，生成后回填表单供编辑确认
  const [aiInstruction, setAiInstruction] = useState('')

  const { data: skills = [], isLoading } = useQuery({
    queryKey: ['skills'],
    queryFn: () => skillsApi.list(),
  })

  const createMutation = useMutation({
    mutationFn: (data: SkillFormData) =>
      skillsApi.create({
        name: data.name,
        slug: data.slug,
        description: data.description,
        instructions: data.instructions,
        enabled: data.enabled,
        disable_model_invocation: data.disableModelInvocation,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['skills'] })
      closeDialog()
      toast('技能已创建')
    },
    onError: (err: Error) => setFormError(err.message),
  })

  const updateMutation = useMutation({
    mutationFn: ({ id, data }: { id: string; data: SkillFormData }) =>
      skillsApi.update(id, {
        name: data.name,
        slug: data.slug,
        description: data.description,
        instructions: data.instructions,
        enabled: data.enabled,
        disable_model_invocation: data.disableModelInvocation,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['skills'] })
      closeDialog()
      toast('技能已保存')
    },
    onError: (err: Error) => setFormError(err.message),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: string) => skillsApi.delete(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['skills'] })
      toast('技能已删除')
    },
    onError: (err: Error) => toast(`删除失败: ${err.message}`),
  })

  // 列表内快速启停：直接 PUT enabled，乐观提示由 invalidate 兜底
  const toggleMutation = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      skillsApi.update(id, { enabled }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['skills'] }),
    onError: (err: Error) => toast(`操作失败: ${err.message}`),
  })

  const previewImportMutation = useMutation({
    mutationFn: (url: string) => skillsApi.previewImport({ url }),
    onSuccess: (preview) => {
      setImportPreview(preview)
      setSelectedImportPaths(
        preview.items.filter((item) => item.valid).map((item) => item.path)
      )
      setImportResult(null)
      setImportError(null)
    },
    onError: (err: Error) => setImportError(err.message),
  })

  const importMutation = useMutation({
    mutationFn: (data: { url: string; paths: string[]; archive_sha256: string }) =>
      skillsApi.importBatch({ ...data, enabled: false }),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ['skills'] })
      setImportResult(result)
      setImportError(null)
      toast(
        `已导入 ${result.imported} 个技能` +
          (result.skipped ? `，跳过 ${result.skipped} 个` : '') +
          (result.failed ? `，失败 ${result.failed} 个` : '')
      )
    },
    onError: (err: Error) => setImportError(err.message),
  })

  // AI 生成技能：把一句话描述交给模型，产出 name/description/instructions 回填表单
  const generateMutation = useMutation({
    mutationFn: (instruction: string) => skillsApi.generate({ instruction }),
    onSuccess: (result) => {
      setForm((prev) => ({
        ...prev,
        name: result.name,
        slug: result.slug,
        description: result.description,
        instructions: result.instructions,
      }))
      toast('已生成，请检查后保存')
    },
    onError: (err: Error) => setFormError(err.message),
  })

  async function handleDelete(skill: CustomSkillItem) {
    const ok = await confirm({
      title: '删除技能',
      description: <>确定要删除技能「{skill.name}」吗？此操作不可撤销。</>,
    })
    if (ok) deleteMutation.mutate(skill.id)
  }

  async function handleExport(skill: CustomSkillItem) {
    try {
      const blob = await skillsApi.export(skill.id)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = `${skill.slug}.zip`
      link.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      toast(err instanceof Error ? err.message : '导出技能失败')
    }
  }

  function openCreate() {
    setEditingItem(null)
    setForm(emptyForm)
    setFormError(null)
    setAiInstruction('')
    setShowDialog(true)
  }

  function openEdit(item: CustomSkillItem) {
    setEditingItem(item)
    setForm({
      name: item.name,
      slug: item.slug,
      description: item.description,
      instructions: item.instructions,
      enabled: item.enabled,
      disableModelInvocation: item.disable_model_invocation,
    })
    setFormError(null)
    setAiInstruction('')
    setShowDialog(true)
  }

  function closeDialog() {
    setShowDialog(false)
    setEditingItem(null)
    setFormError(null)
    setAiInstruction('')
  }

  function openImport() {
    setImportUrl('')
    setImportPreview(null)
    setSelectedImportPaths([])
    setImportResult(null)
    setImportError(null)
    setShowImportDialog(true)
  }

  function toggleImportPath(path: string) {
    setSelectedImportPaths((current) =>
      current.includes(path)
        ? current.filter((item) => item !== path)
        : [...current, path]
    )
  }

  function toggleAllImportPaths() {
    if (!importPreview) return
    const validPaths = importPreview.items
      .filter((item) => item.valid)
      .map((item) => item.path)
    setSelectedImportPaths((current) =>
      current.length === validPaths.length ? [] : validPaths
    )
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

  const validImportPaths = importPreview
    ? importPreview.items.filter((item) => item.valid).map((item) => item.path)
    : []
  const allImportsSelected =
    validImportPaths.length > 0 &&
    selectedImportPaths.length === validImportPaths.length
  const normalizedSearch = searchQuery.trim().toLocaleLowerCase()
  const filteredSkills = normalizedSearch
    ? skills.filter((skill) =>
        [skill.name, skill.slug, skill.description]
          .join('\n')
          .toLocaleLowerCase()
          .includes(normalizedSearch)
      )
    : skills

  return (
    <div>
      {/* 页面头部 */}
      <div className="flex items-center justify-between mb-5">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">技能</h1>
          <p className="text-muted-foreground text-sm mt-1">
            维护你专属的 Agent 技能。对话时智能体会根据问题按需加载匹配的技能指令，与平台内置技能一起生效。
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button onClick={openImport} variant="outline" className="gap-2 cursor-pointer">
            <Link2 className="h-4 w-4" />
            从链接导入
          </Button>
          <Button onClick={openCreate} className="gap-2 cursor-pointer">
            <Plus className="h-4 w-4" />
            新建技能
          </Button>
        </div>
      </div>

      <div className="mb-6 flex items-center gap-3">
        <div className="w-full max-w-md">
          <Input
            value={searchQuery}
            onChange={(event) => setSearchQuery(event.target.value)}
            placeholder="搜索技能名称、/skill 标识或描述..."
            aria-label="搜索技能"
            leftIcon={<Search />}
            rightIcon={
              searchQuery ? (
                <button
                  type="button"
                  aria-label="清空搜索"
                  className="text-muted-foreground transition-colors hover:text-foreground"
                  onClick={() => setSearchQuery('')}
                >
                  <XCircle />
                </button>
              ) : undefined
            }
            className="bg-card"
          />
        </div>
        {skills.length > 0 && (
          <span className="shrink-0 text-xs text-muted-foreground">
            显示 {filteredSkills.length} / {skills.length}
          </span>
        )}
      </div>

      {/* 技能列表 */}
      {isLoading ? (
        <CardGridSkeleton count={3} />
      ) : skills.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-20">
          <div className="w-16 h-16 rounded-2xl bg-muted/60 flex items-center justify-center mb-4">
            <Sparkles className="h-8 w-8 text-muted-foreground/60" />
          </div>
          <p className="text-muted-foreground mb-4">还没有自定义技能，新建一个开始吧</p>
          <Button onClick={openCreate} variant="outline" className="gap-2 cursor-pointer">
            <Plus className="h-4 w-4" />
            新建技能
          </Button>
        </div>
      ) : filteredSkills.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16">
          <Search className="mb-3 h-8 w-8 text-muted-foreground/50" />
          <p className="text-sm text-muted-foreground">
            没有找到与“{searchQuery.trim()}”匹配的技能
          </p>
          <Button
            onClick={() => setSearchQuery('')}
            variant="ghost"
            className="mt-2 cursor-pointer"
          >
            清空搜索
          </Button>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 animate-in fade-in-0 duration-500">
          {filteredSkills.map((skill) => (
            <div
              key={skill.id}
              className="group relative rounded-2xl border border-border bg-card p-4 transition-all duration-200 hover:shadow-lg hover:border-primary/20 hover:-translate-y-0.5"
            >
              <div className="flex items-start gap-3">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/8">
                  <Sparkles className="h-4.5 w-4.5 text-primary" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex min-w-0 items-center gap-2">
                    <h3 className="truncate text-[15px] font-semibold">{skill.name}</h3>
                    {skill.enabled ? (
                      <Badge variant="outline" className="h-5 shrink-0 border-green-200 bg-green-50 px-1.5 text-[10px] text-green-700">
                        已启用
                      </Badge>
                    ) : (
                      <Badge variant="outline" className="h-5 shrink-0 px-1.5 text-[10px] text-muted-foreground">
                        已停用
                      </Badge>
                    )}
                  </div>
                  <p className="mt-0.5 truncate font-mono text-[11px] text-muted-foreground">
                    /skill:{skill.slug}
                  </p>
                </div>
              </div>

              {/* 描述 */}
              <p className="mb-3 mt-3 line-clamp-2 min-h-10 text-sm text-muted-foreground">
                {skill.description}
              </p>

              {/* 操作按钮 */}
              <div className="flex items-center gap-1 border-t border-border/60 pt-2.5">
                <div className="flex items-center gap-2 mr-auto">
                  <Switch
                    checked={skill.enabled}
                    onCheckedChange={(checked) => toggleMutation.mutate({ id: skill.id, enabled: checked })}
                  />
                  <span className="text-xs text-muted-foreground">启用</span>
                </div>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 text-xs gap-1 cursor-pointer"
                  onClick={() => openEdit(skill)}
                >
                  <Pencil className="h-3.5 w-3.5" />
                  编辑
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 text-xs gap-1 cursor-pointer"
                  onClick={() => handleExport(skill)}
                >
                  <Download className="h-3.5 w-3.5" />
                  导出
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 text-xs gap-1 text-destructive hover:text-destructive cursor-pointer"
                  onClick={() => handleDelete(skill)}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  删除
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* 创建/编辑对话框 */}
      <Dialog open={showDialog} onOpenChange={closeDialog}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>{editingItem ? '编辑技能' : '新建技能'}</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSubmit} className="space-y-4">
            {/* AI 生成：一句话描述 → 生成 name/description/instructions 回填 */}
            <div className="rounded-lg border border-primary/20 bg-primary/5 p-3 space-y-2">
              <div className="flex items-center gap-1.5 text-sm font-medium text-primary">
                <Wand2 className="h-4 w-4" />
                AI 生成
              </div>
              <Textarea
                value={aiInstruction}
                onChange={(e) => setAiInstruction(e.target.value)}
                placeholder="用一句话描述你想要的技能，例如：我想要一个审查合同风险条款的技能"
                className="min-h-[60px] bg-background"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="gap-1.5 cursor-pointer"
                disabled={generateMutation.isPending || !aiInstruction.trim()}
                onClick={() => {
                  setFormError(null)
                  generateMutation.mutate(aiInstruction.trim())
                }}
              >
                {generateMutation.isPending ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Wand2 className="h-3.5 w-3.5" />
                )}
                {generateMutation.isPending ? '生成中...' : '生成技能'}
              </Button>
              <p className="text-xs text-muted-foreground">
                生成结果会填入下方表单，你可以修改后再保存。
              </p>
            </div>

            <div>
              <Label>显示名称</Label>
              <Input
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                placeholder="如：合同条款审查"
                className="mt-1.5"
                required
              />
            </div>
            <div>
              <Label>技能标识</Label>
              <Input
                value={form.slug}
                onChange={(e) => setForm({ ...form, slug: e.target.value.toLowerCase() })}
                placeholder="如：contract-review"
                className="mt-1.5 font-mono"
                pattern="[a-z0-9]+(?:-[a-z0-9]+)*"
                maxLength={64}
                required
              />
              <p className="text-xs text-muted-foreground mt-1">
                使用小写字母、数字和单连字符；在对话中用 <code>/skill:{form.slug || 'name'}</code> 直接调用。
              </p>
            </div>
            <div>
              <Label>技能描述</Label>
              <Textarea
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
                placeholder="一句话说明这个技能擅长什么、什么时候该用。智能体据此判断是否加载该技能。"
                className="mt-1.5 min-h-[72px]"
                required
              />
              <p className="text-xs text-muted-foreground mt-1">
                描述要点明能力与触发场景（如"当用户需要……时使用"），最多 1024 字符。
              </p>
            </div>
            <div>
              <Label>技能指令</Label>
              <Textarea
                value={form.instructions}
                onChange={(e) => setForm({ ...form, instructions: e.target.value })}
                placeholder={'技能被加载后，智能体将遵循这里的完整操作指南。支持 Markdown。\n\n例如：\n## 工作流程\n1. 先检索相关条款\n2. 逐条精读原文\n3. 输出结构化结论'}
                className="mt-1.5 min-h-[200px] font-mono text-xs"
                required
              />
            </div>
            <div className="flex items-center gap-2">
              <Switch
                checked={form.enabled}
                onCheckedChange={(checked) => setForm({ ...form, enabled: checked })}
                id="skill_enabled"
              />
              <Label htmlFor="skill_enabled" className="text-sm font-normal cursor-pointer">
                启用（停用后对话时不加载此技能）
              </Label>
            </div>
            <div className="flex items-center gap-2">
              <Switch
                checked={form.disableModelInvocation}
                onCheckedChange={(checked) => setForm({ ...form, disableModelInvocation: checked })}
                id="skill_manual_only"
              />
              <Label htmlFor="skill_manual_only" className="text-sm font-normal cursor-pointer">
                仅允许通过 /skill 指令手动调用，不让智能体自动选择
              </Label>
            </div>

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
              <Button type="button" variant="outline" onClick={closeDialog} className="cursor-pointer">
                取消
              </Button>
              <Button type="submit" disabled={createMutation.isPending || updateMutation.isPending} className="cursor-pointer">
                {createMutation.isPending || updateMutation.isPending ? '提交中...' : editingItem ? '保存' : '创建'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog open={showImportDialog} onOpenChange={setShowImportDialog}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>从链接导入技能</DialogTitle>
          </DialogHeader>
          <div className="space-y-4">
            <div>
              <Label>技能链接</Label>
              <Input
                value={importUrl}
                onChange={(e) => {
                  setImportUrl(e.target.value)
                  setImportPreview(null)
                  setImportResult(null)
                  setImportError(null)
                }}
                placeholder="GitHub 技能目录、标准 ZIP 或 SKILL.md 链接"
                className="mt-1.5"
                required
              />
              <p className="mt-1 text-xs text-muted-foreground">
                支持 GitHub <code>tree</code> 目录链接，可一次发现并选择多个技能；也支持标准 ZIP 和单个 SKILL.md。导入后默认停用。
              </p>
            </div>

            {importPreview && !importResult && (
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <div className="text-sm">
                    发现 <strong>{importPreview.items.length}</strong> 个技能，
                    其中 <strong>{validImportPaths.length}</strong> 个可导入
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={toggleAllImportPaths}
                    disabled={validImportPaths.length === 0}
                  >
                    {allImportsSelected ? '取消全选' : '全选可导入'}
                  </Button>
                </div>
                <div className="max-h-[360px] space-y-2 overflow-y-auto pr-1">
                  {importPreview.items.map((item) => (
                    <label
                      key={item.path}
                      className={`flex gap-3 rounded-xl border p-3 ${
                        item.valid
                          ? 'cursor-pointer border-border bg-card'
                          : 'cursor-not-allowed border-border/60 bg-muted/30 opacity-70'
                      }`}
                    >
                      <input
                        type="checkbox"
                        className="mt-1 size-4 accent-primary"
                        checked={selectedImportPaths.includes(item.path)}
                        disabled={!item.valid}
                        onChange={() => toggleImportPath(item.path)}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-2">
                          <strong className="truncate text-sm">
                            {item.name || item.path}
                          </strong>
                          {item.slug && (
                            <code className="text-xs text-muted-foreground">
                              /skill:{item.slug}
                            </code>
                          )}
                          {item.disable_model_invocation && (
                            <Badge variant="outline" className="text-[10px]">
                              仅手动调用
                            </Badge>
                          )}
                        </span>
                        <span className="mt-1 block truncate font-mono text-xs text-muted-foreground">
                          {item.path}
                          {item.resource_count > 0
                            ? ` · ${item.resource_count} 个资源文件`
                            : ''}
                        </span>
                        {item.description && (
                          <span className="mt-1 line-clamp-2 block text-xs text-muted-foreground">
                            {item.description}
                          </span>
                        )}
                        {item.error && (
                          <span className="mt-1 block text-xs text-destructive">
                            {item.error}
                          </span>
                        )}
                      </span>
                    </label>
                  ))}
                </div>
              </div>
            )}

            {importResult && (
              <div className="space-y-2 rounded-xl border border-border bg-muted/20 p-3">
                <p className="text-sm font-medium">
                  导入完成：成功 {importResult.imported}，跳过{' '}
                  {importResult.skipped}，失败 {importResult.failed}
                </p>
                <div className="max-h-52 space-y-1 overflow-y-auto">
                  {importResult.items.map((item) => (
                    <div
                      key={item.path}
                      className="flex items-start justify-between gap-3 text-xs"
                    >
                      <span className="min-w-0">
                        <span className="font-medium">
                          {item.name || item.path}
                        </span>
                        <span className="ml-2 font-mono text-muted-foreground">
                          {item.path}
                        </span>
                      </span>
                      <span
                        className={
                          item.status === 'imported'
                            ? 'shrink-0 text-green-700'
                            : 'shrink-0 text-destructive'
                        }
                      >
                        {item.status === 'imported'
                          ? '已导入'
                          : item.error || (item.status === 'skipped' ? '已跳过' : '失败')}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {importError && (
              <div className="rounded-lg border border-red-200 bg-red-50 p-2.5 text-xs text-red-700">
                <div className="flex items-center gap-1.5">
                  <XCircle className="h-3.5 w-3.5" />
                  <span>{importError}</span>
                </div>
              </div>
            )}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setShowImportDialog(false)}
              >
                关闭
              </Button>
              {!importResult && (
                <Button
                  type="button"
                  disabled={
                    previewImportMutation.isPending ||
                    importMutation.isPending ||
                    !importUrl.trim()
                  }
                  onClick={() => {
                    setImportError(null)
                    previewImportMutation.mutate(importUrl.trim())
                  }}
                >
                  {previewImportMutation.isPending ? '解析中...' : '解析技能'}
                </Button>
              )}
              {importPreview && !importResult && (
                <Button
                  type="button"
                  disabled={
                    importMutation.isPending ||
                    selectedImportPaths.length === 0
                  }
                  onClick={() => {
                    if (!importPreview) return
                    setImportError(null)
                    importMutation.mutate({
                      url: importUrl.trim(),
                      paths: selectedImportPaths,
                      archive_sha256: importPreview.archive_sha256,
                    })
                  }}
                >
                  {importMutation.isPending
                    ? '导入中...'
                    : `导入已选（${selectedImportPaths.length}）`}
                </Button>
              )}
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  )
}

export default Skills
