import { Database, ChevronDown } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import { useState } from 'react'
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuCheckboxItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu'
import { useAuth } from '@/lib/auth-context'
import { SPRING_SWAP } from '@/lib/ease'
import { cn } from '@/lib/utils'

interface KnowledgeBaseItem {
  id: string
  name: string
  // 归属/可见性：用于按「个人 / 组织公共 / 共享给我」分组展示
  owner_user_id?: string | null
  visibility?: string | null
}

interface KbSelectorProps {
  /** 可选知识库列表 */
  knowledgeBases: KnowledgeBaseItem[]
  /** 已选知识库 ID（按选中顺序，首个作为后端主库 kb_ids[0]，权重更高） */
  selectedKbIds: string[]
  /** 切换某个知识库的选中状态（多选） */
  onToggle: (kbId: string) => void
}

// 库分组类型：个人（自己创建）/ 组织公共 / 共享给我。
type KbGroupKey = 'mine' | 'org' | 'shared'

const GROUP_LABELS: Record<KbGroupKey, string> = {
  mine: '个人知识库',
  org: '组织公共',
  shared: '共享知识库',
}

// 分组渲染顺序：个人 > 组织公共 > 共享给我（与知识库管理页关系档位一致）。
const GROUP_ORDER: KbGroupKey[] = ['mine', 'org', 'shared']

/**
 * 知识库多选器：作为选择入口。未选时显示「知识库」文本；已选时隐藏文本，仅在数据库图标
 * 后显示一个圆形数字角标表示已选数量。选中的具体知识库由独立的 KbSelectionList 区域渲染。
 *
 * 下拉内按库类型分组（个人 / 组织公共 / 共享给我），便于区分不同来源的知识库。
 */
function KbSelector({ knowledgeBases, selectedKbIds, onToggle }: KbSelectorProps) {
  const { isOwner } = useAuth()
  const reduce = useReducedMotion() ?? false
  const [open, setOpen] = useState(false)
  const count = selectedKbIds.length

  // 单个库归类：自己创建归「个人」；否则按可见性区分组织公共 / 共享给我。
  function groupOf(kb: KnowledgeBaseItem): KbGroupKey {
    if (isOwner(kb.owner_user_id ?? null)) return 'mine'
    if (kb.visibility === 'organization') return 'org'
    return 'shared'
  }

  // 按分组聚合并保留库原有顺序。
  const grouped = GROUP_ORDER.map((key) => ({
    key,
    items: knowledgeBases.filter((kb) => groupOf(kb) === key),
  })).filter((g) => g.items.length > 0)

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger>
        <button
          type="button"
          aria-label={count > 0 ? `知识库（已选 ${count} 个）` : '选择知识库'}
          className={cn(
            'inline-flex h-8 min-w-0 max-w-52 cursor-pointer items-center gap-1.5 rounded-xl px-3 text-sm text-muted-foreground outline-none transition-colors',
            'hover:bg-foreground/[0.06] hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring',
            'data-[state=open]:bg-foreground/[0.06] data-[state=open]:text-foreground',
          )}
        >
          <span aria-hidden="true" className="flex size-4 shrink-0 items-center justify-center">
            <Database className="size-3.5" />
          </span>
          <span className="min-w-0 truncate">
            {count > 0 ? `${count} 个知识库` : '知识库'}
          </span>
          {count > 0 ? (
            <span className="ml-auto flex h-4 min-w-4 shrink-0 items-center justify-center rounded-full bg-foreground/[0.08] px-1 text-[10px] font-medium leading-none text-foreground tabular-nums">
              {count}
            </span>
          ) : null}
          <motion.span
            aria-hidden="true"
            animate={{ rotate: open ? 180 : 0 }}
            transition={reduce ? { duration: 0 } : SPRING_SWAP}
            className="flex size-4 shrink-0 items-center justify-center"
            data-chevron
          >
            <ChevronDown className="size-4" />
          </motion.span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent side="bottom" align="start" className="max-h-96 overflow-y-auto">
        {knowledgeBases.length === 0 ? (
          <div className="px-3 py-2 text-xs text-muted-foreground">暂无可用知识库</div>
        ) : (
          grouped.map((group, idx) => (
            <div key={group.key}>
              {idx > 0 && <DropdownMenuSeparator />}
              <DropdownMenuLabel className="text-xs text-muted-foreground font-normal">
                {GROUP_LABELS[group.key]}
              </DropdownMenuLabel>
              {group.items.map((kb) => (
                <DropdownMenuCheckboxItem
                  key={kb.id}
                  checked={selectedKbIds.includes(kb.id)}
                  onCheckedChange={() => onToggle(kb.id)}
                  closeOnSelect={false}
                >
                  {kb.name}
                </DropdownMenuCheckboxItem>
              ))}
            </div>
          ))
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export default KbSelector
