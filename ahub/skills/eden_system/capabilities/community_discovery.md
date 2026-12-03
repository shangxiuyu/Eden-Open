## 能力：外部社区只读检索 (`community_discovery`)

- 工具：
  - `discover_community_content(platform, query, limit)`: 检索 `github` / `x` / `youtube` / `bilibili` / `jike` / `xiaoyuzhou` / `wechat` / `web` 或 `auto`（并行检索多平台）。
  - `inspect_community_url(url)`: 读取具体 URL 的标题、摘要、封面 `cover`、配图 `images` 与视频 `videos`。
- 使用原则：
  - 仅用于只读探索与核验；不要编造未返回的链接、图片或视频 URL。
  - 返回的 `images` / `cover` / `videos` 与 `url` 可直接传入 `publish_moment` 的 `images`、`videos` 与 `card`（`kind: "link"`），系统会自动对受防盗链保护的图片进行本地安全缓存。

