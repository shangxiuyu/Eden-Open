
# Eden Frontend Export

This is a standalone export of the Eden frontend application.

## Getting Started

1.  Current location: `AgentX/eden_frontend_export`
2.  Install dependencies:
    ```bash
    npm install
    # or
    pnpm install
    # or
    yarn install
    ```
3.  Run the development server:
    ```bash
    npm run dev
    ```

## Project Structure

- `src/client`: The main frontend source code.
- `src/shared`: Shared types and utilities used by the client.
- `vite.config.ts`: Configuration for Vite (bundler).
- `tsconfig.json`: TypeScript configuration.
- `package.json`: Project dependencies and scripts.

## Note

This package has been decoupled from the original monorepo workspace. Backend-specific code and dependencies have been removed.
