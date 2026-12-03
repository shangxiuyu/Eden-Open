import { lazy } from "react";
import type { SyntaxHighlighterProps } from "react-syntax-highlighter";

type SharedSyntaxHighlighterProps = SyntaxHighlighterProps & {
  isDarkTheme?: boolean;
  theme?: string;
};

// Keep language registration and theme selection in one lazy boundary so every
// Markdown surface loads the same Prism implementation and supported languages.
export const SyntaxHighlighter = lazy(() =>
  Promise.all([
    import("react-syntax-highlighter/dist/esm/prism-light"),
    import("react-syntax-highlighter/dist/esm/styles/prism/one-dark"),
    import("react-syntax-highlighter/dist/esm/styles/prism/one-light"),
    import("react-syntax-highlighter/dist/esm/languages/prism/bash"),
    import("react-syntax-highlighter/dist/esm/languages/prism/css"),
    import("react-syntax-highlighter/dist/esm/languages/prism/javascript"),
    import("react-syntax-highlighter/dist/esm/languages/prism/json"),
    import("react-syntax-highlighter/dist/esm/languages/prism/jsx"),
    import("react-syntax-highlighter/dist/esm/languages/prism/markdown"),
    import("react-syntax-highlighter/dist/esm/languages/prism/python"),
    import("react-syntax-highlighter/dist/esm/languages/prism/tsx"),
    import("react-syntax-highlighter/dist/esm/languages/prism/typescript"),
    import("react-syntax-highlighter/dist/esm/languages/prism/yaml"),
  ]).then(([module, oneDark, oneLight, bash, css, javascript, json, jsx, markdown, python, tsx, typescript, yaml]) => {
    const Prism = module.default;
    Prism.registerLanguage("bash", bash.default);
    Prism.registerLanguage("sh", bash.default);
    Prism.registerLanguage("shell", bash.default);
    Prism.registerLanguage("css", css.default);
    Prism.registerLanguage("javascript", javascript.default);
    Prism.registerLanguage("js", javascript.default);
    Prism.registerLanguage("json", json.default);
    Prism.registerLanguage("jsx", jsx.default);
    Prism.registerLanguage("markdown", markdown.default);
    Prism.registerLanguage("md", markdown.default);
    Prism.registerLanguage("python", python.default);
    Prism.registerLanguage("py", python.default);
    Prism.registerLanguage("tsx", tsx.default);
    Prism.registerLanguage("typescript", typescript.default);
    Prism.registerLanguage("ts", typescript.default);
    Prism.registerLanguage("yaml", yaml.default);
    Prism.registerLanguage("yml", yaml.default);

    return {
      default: ({ isDarkTheme, theme, ...props }: SharedSyntaxHighlighterProps) => {
        const isDark = isDarkTheme ?? (typeof theme === "string" ? (theme === "dark" || theme.startsWith("dark-")) : false);
        return <Prism {...props} style={isDark ? oneDark.default : oneLight.default} />;
      },
    };
  }).catch((err) => {
    console.warn("[SyntaxHighlighter] Failed to dynamically load Prism modules, falling back to plain code block:", err);
    return {
      default: ({ children, className }: SharedSyntaxHighlighterProps) => (
        <pre className={className} style={{ margin: 0, padding: "0.75rem", borderRadius: "6px", overflowX: "auto" }}>
          <code>{children}</code>
        </pre>
      ),
    };
  })
);
