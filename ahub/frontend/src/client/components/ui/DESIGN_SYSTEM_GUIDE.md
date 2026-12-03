# Eden Project Design System Guide

This document provides a consolidated overview of the Eden Project's design system, including its philosophy, tokens, and core components.

## 1. Design Philosophy: Neomorphism
The Eden Project utilizes a **Neomorphic (New Skeuomorphic)** design system.
- **Visual Depth**: Uses multi-layer shadows and gradients to create a tactile, convex/concave feel.
- **Micro-interactions**: Subtle scale changes (`hover:scale-[1.02]`, `active:scale-[0.97]`) enhance the physical sensation of interacting with UI elements.

## 2. Design Tokens

### Colors
Defined via CSS variables in `index.css` and mapped in `tailwind.config.js`.

| Category | CSS Variable | Tailwind Class | Description |
| :--- | :--- | :--- | :--- |
| **Primary** | `--color-primary` | `bg-primary` | Main brand color (Desert: #c39e88) |
| **Secondary** | `--color-secondary` | `bg-secondary` | Muted background/secondary actions |
| **Accent** | `--color-accent` | `bg-accent` | Highlight/promotional actions |
| **Background**| `--color-background`| `bg-background`| Main app background |
| **Border** | `--color-border` | `border-border` | Component borders |

### Typography
Optimized for Chinese/English mixed environments.
- **Font Stack**: `-apple-system`, `PingFang SC`, `Microsoft YaHei`, `sans-serif`.
- **Styling**: Controlled via Tailwind's standard `text-*` classes.

### Elevation & Shadows
The system uses a unique three-layer shadow approach:
1. **Ambient Shadow**: Large spread for depth.
2. **Inner Highlight**: Top inset for a "lifted" appearance.
3. **Inner Shadow**: Bottom inset for realistic edges.
- **Utility**: `.shadow-soft` for standard cards/containers.

## 3. Themes
The system supports multiple themes by switching CSS classes on a parent container:
- `.theme-desert`: Default warm, sandy palette.
- `.theme-light`: Standard clean white/blue palette.
- `.theme-dark`: Deep gray/blue palette.

## 4. Core Components (UI Kit)
Located in `src/client/components/ui/`.

### Button
- **Variants**: `default`, `primary`, `secondary`, `destructive`, `outline`, `ghost`, `link`.
- **Sizes**: `sm`, `default`, `md`, `lg`, `xl`, `icon`.
- **Special Props**: `isLoading`, `leftIcon`, `rightIcon`.

### Card
Flexible container for grouping content.
- `CardHeader`, `CardTitle`, `CardDescription`, `CardContent`, `CardFooter`.

### Badge
Small labels for status or tags.
- **Variants**: `default`, `secondary`, `destructive`, `outline`.

### Forms
- `Input`: Standardized text input with consistent border/focus states.
- `Switch`: Toggle control with smooth transitions.

## 5. Implementation Utilities
- **Glassmorphism**: Use `.glass` for containers with backdrop blur and semi-transparent backgrounds.
- **Gradients**: Standardized 135° diagonal gradients for neomorphic buttons.

---
*For technical details on component implementation, see `src/client/components/ui/CLAUDE.md`.*
