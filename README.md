# MyArxiv · 个人科研论文浏览站

[个人网站](https://arxiv.zkkk123.cn/) | [自动更新记录](https://github.com/Aike505/MyArxiv/actions) | [上游模板](https://github.com/MLNLP-World/MyArxiv)

基于 arXiv API、ArxivFeed、GitHub Actions 和 GitHub Pages，保留上游阅读界面。无需模型 API、Zotero API 或邮箱密钥。

## 个人配置

| 项目 | 当前配置 |
|---|---|
| 学科 | cs.DB、cs.AI、cs.CL、cs.IR、cs.LG、cs.MA、cs.SE、cs.HC |
| 缓存 | 7 天（首次构建不保证回溯全部日期） |
| 每学科单次上限 | 150 |
| 自动更新 | 北京时间 09:45 和 12:15（UTC 01:45、04:15），第二次为补偿更新；实际启动可能延迟 |
| 标题高亮 | 22 个研究关键词，见 scripts/config.rhai |
| 作者与会议 | 保留上游规则 |
| 构建引擎 | ArxivFeed v0.1.4 |

## 渐进式论文初读

展开论文后显示原始英文摘要、arXiv、原始 PDF、alphaXiv 三个来源图标；通过 Abstract / AI Overview 切换阅读深度。保留现有 ArxivFeed、GitHub Pages、关键词高亮、更新计划和域名。Alt+T 仅批量展开/折叠类别，Tab 保留正常键盘导航。

- 每日期/学科最多展示 66 篇，按现有研究关键词的标题及摘要匹配得分筛选（核心词权重更高，时间与 ID 打破平局），不超过 66 篇时显示实际篇数，超过时显示 66/缓存内去重总数，不修改原始采集上限。类别片段按展开加载，论文正文按展开实例化，KaTeX 按需加载。页面加载、展开论文及切换学科不会请求 alphaXiv。
- AI Overview 在浏览器端仅读取本站 `overview/status.json`，首次点击加载索引，同一页面共享；有授权的独立内容文件才按需读取。浏览器不再调用 alphaXiv API，不存在此前的 CORS 问题。
- Markdown 采用安全 DOM 节点渲染；保留摘要和 alphaXiv 来源链接。状态展示附有检查时间，未查询、缺失、生成中、已存在、查询失败相互区分。

## alphaXiv 增量状态采集

`scripts/build_overview.py` 在原 arXiv 数据构建完成后，复用页面筛选后的候选论文，按日期及各类别相关性名次轮流安排，跨类别去重。默认检查所有尚未检查或状态到期的候选论文，不再固定限制 60 篇；每轮 120 秒预算、请求间隔至少 0.5 秒，遇 401/403/429、重定向、连续异常或预算耗尽即停止并保存已得结果。若缺少配置的 API Key，则降级为最多 60 篇的状态检查，避免扩大匿名请求。已有状态随 gh-pages 缓存保留，按状态有效期增量刷新，未覆盖论文明确显示未检查。仅发布状态、时间等最小元数据。

接口路径依据 [第三方 SDK](https://github.com/petroslamb/alphaxiv-py)，不是官方稳定 REST 合约。遵守服务方的接口许可、速率限制及 [使用条款](https://www.alphaxiv.org/terms)。维护者已确认取得授权，因此工作流默认开启授权开关；可在 Settings → Secrets and variables → Actions → Variables 设置 `ALPHAXIV_CONTENT_PUBLICATION_AUTHORIZED=false` 停止发布。API Key 必须存入同一仓库的 Actions **Secrets**，名称为 `ALPHAXIV_API_KEY`，不写入前端或仓库。Python 只向固定 alphaXiv HTTPS API 发送 Bearer 认证，不跟随重定向，不打印令牌或解读正文。官方文档明确支持 MCP Bearer 认证，REST 的兼容性由已知论文下载探针实测；HTTP 成功不意味着服务器必然校验了密钥。缺少密钥、探针失败或权限限制时不发布新解读正文。通过探针后为已有解读下载 Markdown 并生成 `overview/content/{id}.json`，图片不额外下载或镜像，仍须具有展示许可。关闭后不恢复旧内容文件。

### 单篇主动同步

在 [Update workflow](https://github.com/Aike505/MyArxiv/actions/workflows/update-feed.yml) 选择 Run workflow，填写 `priority_paper`（如 `2611.31460`，支持多个 ID，以空格或逗号分隔），选择 `overview_scope=priority_only`，即复用已发布的 arXiv 缓存并强制查询指定论文，跳过状态 TTL；选择 `all_due` 则先查指定论文，再补齐全部待检查/过期论文。指定 ID 只匹配页面已有候选，不擅自增加论文。构建日志及状态索引公开匹配与检查结果，不输出密钥或正文。单篇模式仅查询指定论文（25 秒请求预算），不额外查询 Chain-of-Table，自动更新不固定优先 ID。维护者本次带 `[overview-only]` 的测试提交只检测 `2611.31460`，可取消前一轮同组运行任务；普通更新仍遵守增量策略和 120 秒预算。

发布目录：`overview/status.json` 为状态索引，`overview/content/` 为经授权的独立内容文件。没有状态记录表示未检查，不等于没有 AI Overview。状态是上一次构建的快照，而非实时结果；每次更新统计覆盖率并记录在 Actions 摘要。

## 采集与发布容错

`scripts/build_feed.py` 使用 HTTPS arXiv Atom API，按原配置逐学科采集（间隔及有限重试），验证 XML 与论文记录后合并上一次发布的 cache.json。原 ArxivFeed v0.1.4 仅用于渲染：通过本地临时 HTTP 服务读取已验证缓存，保留 Handlebars 模板和 Rhai 高亮逻辑。

全部采集成功时按原缓存窗口清理；部分失败时保留历史条目并合并成功学科；全部失败时直接使用上一次缓存，不调用远程 arXiv 渲染。页面和 feed-status.json 区分 fresh / partial / cached，避免将历史缓存误认为新数据。无有效缓存和新数据时拒绝发布。定时计划与域名不变。

本地已下载 ArxivFeed 后可执行 `python3 scripts/build_feed.py --previous previous-cache.json --cache-only` 验证缓存渲染。

## 使用与维护

1. 在 Actions 页面运行 Update（提交 main 也触发构建）。
2. 构建完成后检查 gh-pages 分支的 index.html 和 cache.json。
3. 在 Settings → Pages 中选择 Deploy from a branch → gh-pages → / (root)；私有仓库需要符合 GitHub Pages 的计划要求。公开站点请勿存放秘密信息。
4. 访问个人网站，按日期和学科展开论文；关键词只高亮，不排除其他论文。
5. 修改 config.toml 管理检索范围、缓存和数量；修改 scripts/config.rhai 管理高亮；修改 .github/workflows/update-feed.yml 管理执行时间。缓存 URL 必须与实际发布路径一致。本项目使用独立子域名 arxiv.zkkk123.cn，华为云 CNAME 指向 aike505.github.io，完全由 GitHub Pages 托管，不经过博客云服务器。Pages 发布分支为 gh-pages；独立域名由 statics/CNAME 和 Actions 保持。缓存直接读取公开 gh-pages 分支中的原始 JSON，避免 HTTPS 证书签发或网站暂时不可访问时影响历史积累。

```mermaid
flowchart LR
  A[arXiv API] --> B[ArxivFeed]
  C[config.toml + Rhai] --> B
  B --> D[HTML + JSON]
  D --> E[GitHub Pages]
```

原始模板文档保留如下，感谢上游项目及贡献者。

---

<p align="center">
<h1 align="center"> <img src="./imgs/icon/ai.png" width="30" />MyArxiv</h1>
</p>


<p align="center">
  	<a href="https://img.shields.io/badge/version-v0.1.0-blue">
      <img alt="version" src="https://img.shields.io/badge/version-v0.1.0-blue?color=FF8000?color=009922" />
    </a>
  <a >
       <img alt="Status-building" src="https://img.shields.io/badge/Status-building-blue" />
  	</a>
  <a >
       <img alt="PRs-Welcome" src="https://img.shields.io/badge/PRs-Welcome-red" />
  	</a>
   	<a href="https://github.com/MLNLP-World/MyArxiv/stargazers">
       <img alt="stars" src="https://img.shields.io/github/stars/MLNLP-World/MyArxiv" />
  	</a>
  	<a href="https://github.com/MLNLP-World/MyArxiv/network/members">
       <img alt="FORK" src="https://img.shields.io/github/forks/MLNLP-World/MyArxiv?color=FF8000" />
  	</a>
    <a href="https://github.com/MLNLP-World/MyArxiv/issues">
      <img alt="Issues" src="https://img.shields.io/github/issues/MLNLP-World/MyArxiv?color=0088ff"/>
    </a>
    <br />
</p>
<div align="center">
<p align="center">
  <a href="#项目动机">项目动机</a>/
  <a href="#项目简介">项目简介</a>/
  <a href="#项目预览">项目预览</a>/
  <a href="#使用说明">使用说明</a>/
  <a href="#快速上手指南">快速上手指南</a>/
  <a href="#定制化指南">定制化指南</a>/
  <a href="#参考资源">参考资源</a>/
  <a href="#致谢">致谢</a>/
  <a href="#组织者">组织者</a>/
  <a href="#贡献者">贡献者</a>
</p>
</div>





---

## <img src="./imgs/icon/motivation.png" width="25" />项目动机

`Arxiv`作为当前最受欢迎的学术论文预印的网站之一，每天有大量的最新学术论文在此网站发布。许多一线研究者，在这样信息爆炸的时代，为了第一时间有效地关注到与自己研究“相关”的学术论文，每天都需要耗费较多时间进行检索和审阅过滤掉“无关”的学术论文，这无疑为大家的科研带来了较大的负担。为了帮助大家高效地、自由地阅览Arxiv最新学术论文，本项目为大家提供了`Arxiv`个性化定制化模版，实现对特定领域的相关内容、作者与学术会议的有效跟进，将`Arxiv`定制化为`MyArxiv`。


本项目所用徽章来自互联网，如侵犯了您的图片版权请联系我们删除，谢谢。

## <img src="./imgs/icon/intro.png" width="25" />项目简介

`MyArxiv`项目基于[`Arxiv官方API`](https://arxiv.org/help/api)与[`Github Actions`](https://docs.github.com/en/actions)相关服务，为大家了提供了`Arxiv`的定制化服务，使用者可以通过配置相关文件，从`Arxiv`每日发布的最新研究成果中，实现个性化地、轻松地阅览属于自己的`Arxiv`网站，其功能如下：

**基本功能**：

- 跟踪指定领域的最新成果
- 缓存指定时段的文章信息

**特色功能**：

- 快速聚焦到文章标题中的指定**关键字**
- 方便注意到文章作者中的指定**学者**
- 及时了解到相关知名**会议、期刊**的学术文章

## <img src="./imgs/icon/resource.png" width="25" />项目预览

使用者可以访问[https://mlnlp-world.github.io/MyArxiv/](https://mlnlp-world.github.io/MyArxiv/)进行对当前项目进行预览，以便更好地熟悉和使用当前项目。

- `MyArxiv`总页面概览：

<img src="./imgs/readme/preview1.png" style="zoom:40%;" />

​	其中包含了指定领域的多天的文章最新更新情况

- 进一步查看领域中更新的文章列表：

​	<img src="./imgs/readme/preview2.png" style="zoom:40%;" />

​	每一个条目中有特定类型的前缀标识（e.g.  `☆` 或 `★`标识是否有高亮的作者）、包含高亮的文章标题（e.g. `Dialogue`）以及相应的会议信息（e.g. `EMNLP 2022`）。

- 更加细化地对感兴趣的文章内容进行查看：

<img src="./imgs/readme/preview3.png" style="zoom:40%;" />

​	其中有包含高亮详细作者列表（e.g. `Qun Liu`）、摘要以及对应的`comment`（e.g. `EMNLP 2022, Long paper, Main conference`）。

## <img src="./imgs/icon/folders.png" width="25" />使用说明

- 单击`标题`展开并仔细查看其摘要。
- 单击`摘要`跳转到对应的`Arxiv`文章。
- 指定关键字、指定学者和会议/期刊信息的高亮显示。
- 通过文章条目前缀标识区分论文是新提交的还是更新的`♻`。
- 通过文章条目前缀标识区分论文是否由高亮的作者撰写的`☆` 或`★`。
- 使用`Tab`键展开/折叠所有文章。
- 实现了对于Latex公式的渲染。
- 支持深色/浅色模式。

## <img src="./imgs/icon/catalogue.png" width="25" />快速上手指南

使用MyArxiv实现个人定制的Arxiv，使用默认设置快速上手，步骤如下：

<details open="open">
  <summary>Get Start</summary>
  <ul>
       <li><a href="#create-repo"> ➤ 1. 建立仓库</a></li>
       <li><a href="#modify-cachr-url"> ➤ 2. 修改cachr url</a></li>
       <li><a href="#github-pages-start"> ➤ 3. Github pages设置</a></li>
  </ul>
</details>

<h4 id="create-repo">1. 建立仓库</h4>

当前MyArxiv仓库为模版仓库，当我们建立属于自己的MyArxiv时，需要从当前模版新建仓库到自己的Github账号下。

<img src="./imgs/tutorial/1.1.1.png" style="zoom:50%;" />

假设仓库地址为`github.com/username/reponame`，便于后续说明。

<img src="./imgs/tutorial/1.1.2.png" style="zoom:40%;" />

<h4 id="modify-cachr-url">2. 修改cachr url</h4>

修改`config.toml`中文件中的`cache_url`设置（MyArxiv数据缓存地址，该地址设置与你托管当前项目的网站地址相关），将其对应的Github账户，从`MLNLP-World`修改为自己当前的账户，如下图所示：

<img src="./imgs/tutorial/1.2.1.png" style="zoom:50%;" />

<h4 id="github-pages-start">3. Github pages设置</h4>

进入当前Repo对应的Settings后，进入Pages页面，设置`Branch`为`gh-pages`分支。

<img src="./imgs/tutorial/1.3.1.png" style="zoom:40%;" />

使用至此，你已经基于`MyArxiv`的默认配置实现了快速上手，直接访问Github Pages对应的网页`username.github.io/MyArxiv`，可以查看属于自己的`MyArxiv`:

<img src="./imgs/tutorial/1.3.2.png" style="zoom:40%;" />

## <img src="./imgs/icon/cog.png" width="25" />定制化指南

MyArxiv是高度可定制化的，使用者可以根据自己的实际需求进行更改，实现个性化定制，如下内容对于可定制化的部分进行说明。

<details open="open">
  <summary>Build Steps</summary>
  <ul>
        <li><a href="#website-settings"> ➤ 1. 托管网站设置</a></li>
        <li><a href="#Arxiv-domain"> ➤ 2. Arxiv领域偏好设置 </a></li>
        <li><a href="#highlight-scripts"> ➤ 3. 高亮脚本设置 </a></li>
        <li><a href="#workflow-settings"> ➤ 4. workflow设置 </a></li>
        <li><a href="#MyArxiv-website-settings"> ➤ 5. MyArxiv网页设置 </a></li>
        <li><a href="#Github-Pages-settings"> ➤ 6. Github Pages设置 </a></li>
  </ul>
</details>

<h4 id="website-settings">1. 托管网站设置</h4>

`config.toml`配置文件中，个人网站相关设置部分如下图所示：

<img src="./imgs/tutorial/2.1.1.png" style="zoom:45%;" />

此部分与个人MyArxiv托管的网站设置相关，默认设置如下：

```toml
site_title = "MyArxiv"
limit_days = 7
cache_url = "https://mlnlp-world.github.io/MyArxiv/cache.json"
```

- `site_title`：MyArxiv网站名称，默认为`"MyArxiv"`。

- `limit_days`：MyArxiv网站所缓存的过去几天的最新论文，默认为缓存过去`7`天的最新论文。

- `cache_url`：MyArxiv数据缓存地址，该地址设置与你托管当前项目的网站地址相关。
  - 若使用默认的Github Pages，那么会在`username.github.io`域名上托管该项目，项目具体地址为`username.github.io/reponame`，就要将`cache_url`设置为`username.github.io/reponame/cache.json`。
  - 若使用其他域名`yourarxivdomain`托管该项目，则要将`cache_url`使用对应的网址进行替换，设置为`yourarxivwebsite/cache.json`。

<h4 id="Arxiv-domain">2. Arxiv领域偏好设置</h4>

`config.toml`配置文件中，Arxiv领域偏好设置部分如下图所示：

<img src="./imgs/tutorial/2.2.1.png" style="zoom:45%;" />

此部分与个人定制的Arxiv领域配置相关，设置的样例如下：

```toml
[[sources]]
limit = 150
category = "cs.CL"
title = "Computation and Language"
```

- `limit`：每天更新当前Arxiv领域中的论文数目，默认为`150`，(*一般来说，大部分单领域Arxiv论文的每日更新数目不会超过150*。)
- `category`：所感兴趣的Arxiv文章领域标识，需根据[Arxiv](https://arxiv.org/)官网查找对应领域的标识。
- `title`：领域标识对应的领域名称，需根据[Arxiv](https://arxiv.org/)官网查找对应领域的名称。

上述设置为一个Arxiv领域对应的设置单元样例，默认设置涵盖NLP研究者主要关注的Arxiv中`cs.CL`、`cs.CV`、`cs.IR`、`cs.LG`以及`cs.MM`领域，使用者可以根据自己的研究偏好参照上述说明进行更改。

<h4 id="highlight-scripts">3. 高亮脚本设置</h4>

`config.toml`配置文件中，高亮脚本设置部分如下图所示：

<img src="./imgs/tutorial/2.3.1.png" style="zoom:45%;" />

此部分与个人定制的高亮信息相关，使用者在此部分可以根据自己的研究偏好，进一步添加定制化高亮信息。

```toml
[scripts]
highlight_title = "scripts/highlight_title.rhai"
highlight_author = "scripts/highlight_author.rhai"
highlight_conference = "scripts/highlight_conference.rhai"
```

目前所支持的高亮信息，包括文章标题、作者和会议名称三个方面。然而此部分所给出的信息只有脚本文件的位置，使用者需要转移到脚本文件夹`./scripts`下修改对应的高亮配置文件`./scripts/config.rhai`，其中文件中相关设置部分如下：

<img src="./imgs/tutorial/2.4.1.png" style="zoom:45%;" />

在`./scripts/config.rhai`中，定制化改动如下：

- `let titles = titles_model + titles_method + titles_type;`：标题的高亮可以自定义其内容，默认由***模型***、***方法***以及***类型***三部分组成：
  - `let titles_type = ["Dataset", "Survey"];`：添加需要高亮的文章类型；
  - `let titles_model = ["BERT", "GPT", "Transformer"];`添加需要高亮的文章模型信息；
  - `let titles_method = ["Pre-train", "Pretrain", "Prompt", "Self-Supervised"];`添加需要高亮的文章方法信息；
- `let authors_array = ["Yann LeCun", "Geoffrey Hinton", "Yoshua Bengio"];`添加需要高亮的作者信息；
- `let conferences = [];` 高亮的会议列表，默认包含了当前AI领域的大部分主流会议信息；

<h4 id="workflow-settings">4. workflow设置</h4>

workflow设置位于文件`./.github/workflows/update-feed.yml`中：

<img src="./imgs/tutorial/2.5.1.png" style="zoom:45%;" />

可以参考如下部分需要对此文件进行修改。

- `name: workflowname`：对Workflow进行命名，默认为`Update`。

- `- cron: "12 5 * * *"`：对Workflow运行的时间进行设置，即对MyArxiv每天更新的时间进行设置，*可以参考[crontab](https://crontab.guru/)，对时间进行调整*。

<h4 id="MyArxiv-website-settings">5. MyArxiv网页设置</h4>

完成MyArxiv个性定制化后，下面进行网页显示的修改，主要修改目标文件为`./includes/index.hbs`，使用者可以根据自己的风格喜好对网页格式进行各类更改，如下提供两个更改样例:

- 网页标题的修改：

  在`index.hbs`中，网页标题相关配置如下所示：

  <img src="./imgs/tutorial/2.6.1.png" style="zoom:50%;" />

  - 其中位于`line 56`的蓝线高亮部分为当前配置的网页标题，使用者可以自行进行更改：

    ```js
    <div class="header-title">
                    NAME YOU LIKE
                </div>
    ```

  - 其中位于`index.hbs `中`line 50 `的分区中已经注释掉的部分中，红线高亮部分表示将自己的`MyArxiv`仓库地址进行链接并对标题进行重新命名的相关设置，可以使用此设置，替代默认的网页标题，修改格式如下：

    ```js
        <div style="display:flex; justify-content:space-between; align-items:flex-end;">
            <div>
                <a href="https://github.com/username/reponame" style="text-decoration: none;">
                    <div class="header-title">
                        <span class="header-title-preffix">NAME YOU LIKE
                    </div>
                </a>
            </div>
    ```

- 徽章的修改：

  在`index.hbs`中，网页标题相关配置如下所示：

  <img src="./imgs/tutorial/2.7.1.png" style="zoom:45%;" />
  
  - 其中位于`line 125`的蓝线高亮部分为当前配置的网页时间戳，使用者可以根据自己需要进行自行更改：
  
    ```js
    {{time_format build_time "%F %T %Z"}}
    ```
  
  - 其中位于`index.hbs `中`line 119 `的分区中已经注释掉的部分中，红线高亮部分表示使用shield.io实时更新当前workflow的build时间戳，对`index.hbs`中`line 118`链接的workflow地址进行修改；可以使用此设置，设置徽章替代默认的网页时间戳，修改格式如下：
  
    ```js
    <img id="build-timestamp-badge"
                         src="https://img.shields.io/github/workflow/status/username/reponame/workflowname?label={{time_format
                        build_time "%F %T %Z"}}&style=for-the-badge"
                    alt="{{time_format build_time "%F %T %Z"}}">
    ```

    其中涉及`workflowname`需要与`./.github/workflows/update-feed.yml`中的`name`的保持一致。

配置修改完成，将上述更改提交至个人的Github仓库。

<h4 id="Github-Pages-settings">6. Github Pages设置</h4>

在完成上述定制后，需要对个人的MyArxiv库Github Pages进行设置，将项目进行托管：

- 访问`Github Pages`设置`https://github.com/username/reponame/settings/pages`

  <img src="./imgs/tutorial/2.8.1.png" style="zoom:40%;" />

- 若使用`username.github.io`来托管MyArxiv，则：
  - 将其中的`Branch`设置为`gh-pages`分支；
  - 成功Build后，定制化结束；
  - 访问`username.github.io./reponame`，即可实现MyArxiv的定制化访问
  
- 若使用其他域名来托管MyArxiv，则：
  - 将其中的`Branch`设置为`gh-pages`分支；
  - 将自己的域名填入`Custom Domain`;
  - 在`./statics`文件夹下新建`CNAME`文件，将域名写入其中:
  
    ```shell
    >> cd ./statics
    >> touch CNAME
    >> echo "your domain" > CNAME
    ```
  - 成功Build后，定制化结束；
  - 访问`username.github.io/reponame`，即可实现MyArxiv的定制化访问

到这里，就实现了`MyArxiv`的定制化。**Enjoy *YourArxiv*  !**

## <img src="./imgs/icon/link.png" width="25" />参考资源
该项目部分参考如下项目：
- [ArxivFeed Template](https://github.com/NotCraft/ArxivDaily)
- Powered By [ArxivFeed](https://github.com/NotCraft/ArxivFeed)

## <img src="./imgs/icon/thanks.png" width="25" />致谢
感谢如下项目对本项目提供的帮助：
- [Osmosfeed](https://github.com/osmoscraft/osmosfeed)
- [AlongWY Version](https://github.com/AlongWY/ArxivDaily)
- [LooperXX Osmosfeed Version](https://github.com/LooperXX/ArxivDaily-Old)

## <img src="./imgs/icon/organizer.png" width="25" />组织者
感谢以下同学对本项目的组织

<a href="https://github.com/AlongWY">  <img src="./imgs/profile/yunlong_feng.png"  width="80" /></a>
<a href="https://github.com/LooperXX">  <img src="./imgs/profile/xiao_xu.jpg"  width="80" /></a>
<a href="https://github.com/YudiZh">  <img src="./imgs/profile/yudi_zhang.jpg"  width="80" /></a>
<a href="https://github.com/yizhen20133868">  <img src="./imgs/profile/libo_qin.jpg"  width="80" /></a>



## <img src="./imgs/icon/heart.png" width="25" />贡献者
感谢以下同学对本项目的支持与贡献

<a href="https://github.com/AlongWY">  <img src="./imgs/profile/yunlong_feng.png"  width="80" /></a>
<a href="https://github.com/LooperXX">  <img src="./imgs/profile/xiao_xu.jpg"  width="80" /></a>
<a href="https://github.com/YudiZh">  <img src="./imgs/profile/yudi_zhang.jpg"  width="80" /></a>
<a href="https://github.com/entslscheia">  <img src="./imgs/profile/yu_gu.png"  width="80" /></a>

