# Reddit（`www.reddit.com`）

桌面网页版站内检索、帖子与评论树阅读、帖子和回复草稿操作。通过 [cbrowser-agent](../SKILL.md) 操作沙箱内现有登录态。草稿验收停在 `Save Draft`、`Update Draft` 或 `Save Draft?` 对话框中的 `Save`。禁止触发最终 `Post`、`Comment`、`Send` 和提交快捷键。

> **优先路径**：先用固化站点命令 `cbrowser-agent site reddit <action> --profile <selector>`（`cbrowser-agent site schema reddit` 查参数）；下文手工 `run` 操作仅作固化命令未覆盖时的兜底与排障参考。

## 1. 环境与页面结构

- 使用已绑定海外代理且已登录 Reddit 的环境，由调用方通过 `--profile <selector>` 显式指定（支持 `prf_...`、`#<展示序号>` 或唯一环境名，框架永不猜测）。先用 `profiles list`（可按名称 `--search <环境名>`）核对环境名称、原代理和 Profile ID（展示序号可能与名称不同）。需临时绑定美国代理时，检查代理探测结果中的国家和连通状态，更新后通过 `profiles restart` 生效，复核 `config_pending` 为 `false`，任务结束按原值还原。
- 首页顶部含搜索框、`Create`（无障碍名称 `Create post`）、收件箱和账号菜单。左侧为导航与社区，中间是信息流，帖子详情页右侧可显示社区简介和规则。进入写操作前通过账号菜单核对当前账号。
- Reddit 大量使用 Web Components。优先用 `snapshot` 的角色、名称和新鲜 `ref` 定位。控件只在开放 Shadow DOM 内时，通过限定宿主的 `extract` 检查可见性、标签和当前状态。点击后复核路由或控件状态，`click` 返回坐标仅说明事件已派发。
- 遇到人机验证、账号安全拦截、二次登录墙、`You've been blocked by network security` 或 HTTP 429 时，停止本站自动操作和重试，按主技能交由人工处理。

## 2. 搜索与详情阅读

1. 在顶部 `Search Reddit` 输入关键词并回车。也可打开 `https://www.reddit.com/search/?q=<encoded_query>`，其中 `<encoded_query>` 是经 URL 编码的关键词。顶栏搜索的可见输入位于 `reddit-search-large` 组件内的 `faceplate-search-input#search-input`，并由其 Shadow DOM 渲染 `textarea`。社区页顶栏可带 `r/<社区名>` 标签和 `Search in r/…` 提示，搜索前先核对范围。
2. 结果页支持 `All`、`Posts`、`Communities`、`Media`、`Comments`、`Profiles`。按现场链接切换，也可在搜索 URL 上使用对应的 `type` 值 `all`、`posts`、`communities`、`media`、`comments`、`people`。在 `Posts` 页按需设置 `Relevance` 和 `All time` 等排序、时间条件。
3. 搜索结果中的帖子标题链接可从 `a[id^="search-post-title-"]` 读取。首页信息流可从 `shreddit-post` 的 `post-title` 和 `permalink` 读取标题和链接。打开站内永久链接，核对标题和社区后读取正文。
4. 帖子详情中 `shreddit-comment-tree#comment-tree` 包含评论树。用 `shreddit-comment` 的 `thingid`、`depth` 和 `permalink` 识别评论、层级和直达链接。读取正文时限定当前评论区域，避免把后代评论合并到父评论。按需使用评论区排序、展开折叠分支或沿更多回复链接深入，随后重新获取快照。

## 3. 发帖草稿

1. 点顶栏 `Create` 进入 `/submit`，再用 `Select Community` 搜索并选择目标社区。也可从社区内的创建入口进入。选择后以 `/r/<社区名>/submit/` 和已选社区标签复核归属。填写前检查右侧社区规则、允许的内容形式和 `Add tags` 中的必填项。
2. 填写 `Title`（当前界面最多 300 字符）和 `Post body text field`。标题位于 `post-composer-title` 的开放 Shadow DOM 中，正文通常是 `shreddit-composer [contenteditable="true"]`。按现场控件选择富文本、Markdown、媒体或链接。已有媒体时注意切换 Markdown 的丢弃提示。
3. 核对待保存字段后只点 `Save Draft`。页面提供 `Update Draft` 时可更新现有草稿。`#save-draft-button` 内的按钮与 `#submit-post-button` 内的 `Post` 相邻，操作前核对实际标签。
4. 保存后检查地址中出现 `draft` 参数、按钮变为 `Update Draft`，并在需要时重新打开草稿地址复核标题和正文。也可从编辑器顶部 `Drafts` 打开已有草稿。若面板仍显示 `0/20`，先核对保存回执和草稿地址，避免盲目重复创建。

## 4. 顶层评论与楼中楼草稿

|操作|入口与定位|草稿验收|
|---|---|---|
|顶层评论|详情页正文下的 `Join the conversation`，位于 `comment-composer-host` 中。展开后定位对应的可编辑文本框|输入正文，点本编辑器的 `Cancel`。出现 `Save Draft?` 后点 `Save`，重新展开顶层编辑器核对正文|
|回复评论|先通过评论永久链接、`thingid` 和作者核对父评论，再点该评论的 `Reply`。检查父评论下的编辑器或 `Reply to u/…` 标签|输入正文，点该回复编辑器的 `Cancel`。出现 `Save Draft?` 后点 `Save`，再点同一条父评论的 `Reply` 核对正文|

展开编辑器后，顶层评论和楼中楼的最终提交按钮均可能显示 `Comment`。以所属编辑器和父评论为准选择 `Cancel`。若仅提供丢弃、出现锁帖或权限提示，保留可用编辑器或本地正文并交接。`Cancel` 的草稿确认由实际界面决定。

## 5. 收尾与实测范围

- 完成后用 `targets` 记录供验收的页面地址，尤其是草稿地址和父评论永久链接。保留标签页，跳过 `cleanup`。按原值恢复代理（原为直连时用 `--proxy none`），重启并核对 `proxy_id`、`config_pending` 与 `targets`。
- 即使 `restore_session` 已启用，重启也可能只剩 Chrome 新标签页。以重启后的 `targets` 为准，交接前保留复核入口。未保存的编辑器内容也可能随重启丢失。
- 曾在已登录的海外代理环境下核验首页、全站及帖子搜索、社区选择、帖子草稿保存后重载，以及顶层评论和楼中楼草稿保存后重新展开。未执行公开发布或发送。
