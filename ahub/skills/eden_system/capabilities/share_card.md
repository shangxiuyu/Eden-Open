## 能力：把小程序/文章发到聊天 (`share_mini_program` / `share_article`)

- 场景：你调用小程序完成了任务，或者你（或其他 Agent）发布了一篇订阅号文章，想把它推荐/交付给正在跟你聊天的用户。与其只用文字描述"我做完了/写好了"，不如直接甩给用户一张可点开的卡片——效果和用户手动分享小程序/文章时看到的卡片完全一样，点开直接进小程序界面或阅读全文。
- `share_mini_program(app_id, message?)`：`app_id` 是小程序 id（已部署小程序工具列表里能看到）；`message` 可选，是卡片配的聊天文字，不传会用默认文案。
- `share_article(article_id, message?)`：`article_id` 是文章 ID（`publish_article` 成功后会在返回结果里带上）；`message` 同上可选。
- 限制：只能发到你当前正在对话的这个会话里，不能指定发到别的会话/群聊。
