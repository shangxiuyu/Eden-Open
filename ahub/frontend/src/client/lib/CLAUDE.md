# lib/
> L2 | 父级: /CLAUDE.md

## 成员清单

utils.js: className 合并工具，cn() 函数封装 clsx + tailwind-merge
motion.js: Apple 级动画预设库，基于 Spring 物理引擎（snappy/gentle/bouncy/smooth/inertia 配置，fadeInUp/scaleIn/hoverLift/tapScale/pageTransition 变体）

## Apple Spring 动画哲学

**核心公式**: Apple 动效 = Spring 弹簧 + 阻尼落定 + 物理惯性

**三大要素**:
- 自然起势: 不是突然开始
- 优雅落定: 不是戛然而止
- 物理重量感: 像真实物体移动

**禁止**:
- 线性动画 (linear)
- 无阻尼的弹跳
- 同时触发超过 3 个动画

**必须**:
- Spring 物理引擎
- 支持 prefers-reduced-motion
- 使用设计系统的缓动曲线

## Spring 配置时长参考

| 场景 | Spring 配置 | 体感时长 |
|------|-------------|----------|
| 微交互 | stiffness: 400, damping: 30 | ~200ms |
| 元素进场 | stiffness: 300, damping: 35 | ~350ms |
| 页面切换 | stiffness: 200, damping: 40 | ~500ms |
| 弹性强调 | stiffness: 500, damping: 25 | ~300ms |

## 对外接口

### Spring 物理配置
```javascript
import { snappy, gentle, bouncy, smooth, inertia } from '@/lib/motion'
```

### 动画变体
```javascript
import { fadeInUp, scaleIn, slideInLeft, slideInRight, staggerContainer, staggerItem } from '@/lib/motion'
import { hoverLift, tapScale } from '@/lib/motion'
import { modalOverlay, modalContent, pageTransition } from '@/lib/motion'
```

### 使用示例
```jsx
<motion.div variants={fadeInUp} initial="hidden" animate="visible">
  内容
</motion.div>

<motion.button whileHover="hover" whileTap="pressed" variants={tapScale}>
  按钮
</motion.button>
```

[PROTOCOL]: 变更时更新此头部，然后检查 CLAUDE.md
