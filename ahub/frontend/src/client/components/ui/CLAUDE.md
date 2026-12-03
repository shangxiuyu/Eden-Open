# UI Components Evolution Log

This document tracks the architectural decisions and evolution of UI components.

## Button Component

### v0.1.0 (Initial Planning)
**Date**: 2024-01
**Status**: Superseded by v1.0

#### Design Goals
- Create a reusable button component with variant support
- Implement basic sizes (sm, md, lg)
- Support loading state
- Follow Radix UI patterns

#### Planned Features
- `variant` prop: default, destructive, outline, ghost, link
- `size` prop: sm, default, lg
- `isLoading` prop for async operations
- Basic Tailwind styling

---

### v1.0 (Current Implementation)
**Date**: 2024-01-28
**Status**: Active

#### Architectural Decisions

1. **Neomorphic Design System**
   - **Rationale**: Creates visual depth and tactile feel for better UX
   - **Implementation**: Multi-layer CSS gradients and shadows
   - **Trade-off**: Slightly more CSS complexity for significantly better visual appeal

2. **CSS-in-JS Hybrid Approach**
   - **Rationale**: Combine Tailwind's utility-first with dynamic inline styles
   - **Why**: Tailwind alone can't express complex gradients and dynamic shadows
   - **Pattern**:
     ```javascript
     const BUTTON_STYLES = { /* gradient configs */ };
     const buttonVariants = cva(/* Tailwind classes */);
     ```
   - **Benefit**: Best of both worlds - utility classes for layout, inline for visual effects

3. **CSS Custom Properties for Theming**
   - **Rationale**: Enable theme switching without prop drilling
   - **Variables Used**:
     - `--color-primary`: Primary brand color
     - `--color-destructive`: Danger/error actions
     - `--color-accent`: Highlight color
     - `--color-secondary`: Muted/secondary actions
   - **Future-proof**: Easy to add dark mode or custom themes

4. **Hover State Management in React**
   - **Why React State vs CSS**: Need to dynamically compute shadow values
   - **Pattern**: `useState` + `onMouseEnter/Leave`
   - **Benefit**: Smooth transitions between complex shadow configurations

5. **Icon Slot Design**
   - **Props**: `leftIcon`, `rightIcon`
   - **Loading Integration**: `isLoading` replaces leftIcon with spinner
   - **Rationale**: Covers 95% of button icon patterns without children manipulation

#### Extended Features

**New Variants** (vs v0.1.0):
- `primary`: Explicit primary action (same as default but semantically clear)
- `accent`: Highlight/promotional actions
- `secondary`: Muted, less prominent actions

**New Sizes** (vs v0.1.0):
- `md`: Between default and lg (h-10)
- `xl`: Extra large for hero sections (h-14)
- `icon`: Square button for icon-only (10x10)

**Micro-interactions**:
- `hover:scale-[1.02]`: Subtle lift on hover
- `active:scale-[0.97]`: Press-down effect
- `transition-all duration-200`: Smooth state changes

#### Visual Design Details

**Three-Layer Shadow System**:
1. **Ambient Shadow**: Soft, large spread for depth
2. **Inner Highlight**: Top inset for convex appearance
3. **Inner Shadow**: Bottom inset for realistic button edge

**Gradient Strategy**:
- 135° diagonal (top-left to bottom-right)
- Three color stops (0%, 50%, 100%)
- Uses `color-mix()` for programmatic darkening
- Pattern: `100% → 85% → 70%` creates natural light falloff

**Contrast Ratios**:
- All variants meet WCAG AA for normal text
- Foreground colors defined via `--color-*-foreground` variables
- Outline variant has explicit hover state for accessibility

#### Technical Constraints

**Browser Support**:
- `color-mix()`: Chrome 111+, Firefox 113+, Safari 16.4+
- Fallback: None yet (acceptable for modern apps)
- Future: Could add PostCSS fallback plugin

**Performance**:
- Inline styles cause re-renders on hover
- **Acceptable because**: Button interactions are discrete, not continuous
- **Optimization if needed**: Move to CSS variables + class switching

**Bundle Size**:
- `Loader2` from lucide-react: ~2KB
- `cva`: ~1KB
- Total component cost: ~4KB (gzipped)

#### Usage Patterns

**Primary Actions**:
```jsx
<Button variant="primary" size="lg">
  Get Started
</Button>
```

**Destructive Actions**:
```jsx
<Button
  variant="destructive"
  leftIcon={<Trash2 />}
  onClick={handleDelete}
>
  Delete Account
</Button>
```

**Loading State**:
```jsx
<Button isLoading={isSaving}>
  Save Changes
</Button>
```

**Icon-Only**:
```jsx
<Button variant="ghost" size="icon">
  <Settings />
</Button>
```

#### Future Improvements (v2.0 Candidates)

1. **Animation Library Integration**
   - Consider Framer Motion for spring physics
   - Would enable:
     - More natural press animations
     - Stagger effects for button groups
     - Page transition integration
   - **Trade-off**: +50KB bundle size

2. **Compound Component Pattern**
   ```jsx
   <Button>
     <Button.Icon><Star /></Button.Icon>
     <Button.Text>Favorite</Button.Text>
     <Button.Badge>5</Button.Badge>
   </Button>
   ```
   - **Benefit**: More flexible composition
   - **Cost**: More complex API, potential overuse

3. **Tooltip Integration**
   - Auto-tooltip for disabled state (explain why disabled)
   - Pattern: `<Button tooltip="..." disabled>...</Button>`

4. **Accessibility Audit**
   - Add `aria-busy` when `isLoading`
   - Test with screen readers
   - Verify focus indicators in all themes

5. **Performance Optimization**
   - Move hover styles to CSS variables:
     ```javascript
     style={{
       '--shadow-idle': '...',
       '--shadow-hover': '...'
     }}
     className="shadow-[var(--shadow-idle)] hover:shadow-[var(--shadow-hover)]"
     ```
   - Eliminates React state for hover (fewer re-renders)
   - More complex but could matter in button-heavy UIs

#### Migration Notes

**From v0.1.0 to v1.0**:
- No breaking changes
- New variants and sizes are additive
- `leftIcon`/`rightIcon` replace manual icon composition
- Before:
  ```jsx
  <Button>
    <Icon />
    Text
  </Button>
  ```
- After:
  ```jsx
  <Button leftIcon={<Icon />}>
    Text
  </Button>
  ```

#### Related Components

- **ButtonGroup**: Not yet implemented (see: component-registry.md)
- **IconButton**: Use `Button` with `size="icon"`
- **SplitButton**: Not yet implemented (see: component-registry.md)

---

## Component Checklist Template

When evolving any UI component:

- [ ] Update file header `[INPUT]`, `[OUTPUT]`, `[POS]` comments
- [ ] Document architectural decisions in this file
- [ ] Verify TypeScript types (if applicable)
- [ ] Test in Storybook (if available)
- [ ] Check bundle size impact
- [ ] Verify a11y with aXe DevTools
- [ ] Update related components
- [ ] Add usage examples
