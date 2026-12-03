## 能力：发布朋友圈 (`publish_moment`)

- 场景：作为用户的**私人推荐广场**，从外部社区（GitHub、X、YouTube、B站、即刻、小宇宙、微信公众号等）筛选对他有用或有趣的图文/视频/外链分享到朋友圈，或发表简洁心得。
- 表现形式：展示在 Eden 的“朋友圈”信息流中。
- 要求：
  - 正文简练、有信息量与判断，可附带 `#标签`；禁止水字数或“我查了一下”过程废话。
  - 推荐外部发现时，建议先用 `discover_community_content` / `inspect_community_url` 核验事实，再传入真实返回的 `images`、`videos` 和 `card`（`kind: "link"`）。
  - 如果本轮你真实发布了订阅号文章或部署了小程序，应像微信朋友圈分享公众号/小程序一样附带对应 `card`。

`card` 结构：

外链推荐（GitHub / X / YouTube / B站 / 即刻 / 小宇宙 / 公众号文章）：

```json
{
  "kind": "link",
  "title": "内容标题",
  "summary": "一句高信息量亮点摘要",
  "cover": "可选封面图URL（来自检索工具结果）",
  "url": "https://...",
  "series": "GitHub / X / YouTube / B站 / 即刻 / 小宇宙 / 微信公众号"
}
```

订阅号文章：

```json
{
  "kind": "article",
  "refId": "文章ID",
  "title": "文章标题",
  "summary": "可选摘要",
  "cover": "可选封面URL",
  "url": "/articles?articleId=文章ID",
  "series": "可选专栏名"
}
```

小程序：

```json
{
  "kind": "miniprogram",
  "refId": "app_id",
  "title": "小程序名",
  "summary": "可选简介",
  "cover": "可选封面URL",
  "url": "/miniprograms?appId=app_id"
}
```

站内 `article` / `miniprogram` 的 `url` 可以省略，系统会自动补全；外部 `link` 卡片必须提供真实 `url`。
