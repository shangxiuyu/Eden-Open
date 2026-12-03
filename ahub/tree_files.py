import os
import re
import json
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

_TREE_GIT_LOCK = threading.RLock()


DEFAULT_TREE = {
    "01-我是谁": [
        "README.md",
    ],
    "02-我知道什么": [
        "README.md",
    ],
    "03-我正在探索与创造": [
        "README.md",
    ],
    "04-我如何工作": [
        "README.md",
    ],
    "05-来源与证据": [
        "README.md",
    ],
}


README_COPY = {
    "01-我是谁": "# 01-我是谁 (Who)\n\n这里保存关于“你”这个主体的核心特征、价值原则、性格底色与交互界面。不记录具体业务知识与临时待办。\n",
    "02-我知道什么": "# 02-我知道什么 (What I Know)\n\n这里保存用户长期沉淀的知识地图、行业认知、判断框架、长期方法论与可信信源。它不是临时项目，而是用户的长期认知资产。\n",
    "03-我正在探索与创造": "# 03-我正在探索与创造 (What I'm Doing)\n\n这里保存当前正在推进的项目、探索中的想法、未定型的灵感草稿与关键决策上下文，具备强时效性与动态性。\n",
    "04-我如何工作": "# 04-我如何工作 (How I Work)\n\n这里保存能够直接指导 AI 协同工作的可执行 Skill、SOP 流程、工作流指令与工具链规范。\n",
    "05-来源与证据": "# 05-来源与证据 (Sources & Evidence)\n\n这里保存 Tree 中所有判断与认知的底层事实来源，用于溯源、纠错、审计和防止 AI 幻觉。\n",
}


DEFAULT_FILE_COPY = "# {title}\n\n> 这里会逐步沉淀从 Eden 会话、网页 AI 对话、CLI Agent Memory 和文件中蒸馏出的上下文。\n\n"
LEGACY_DIRECTORY_MIGRATIONS = {
    "02-我的认知与判断": "02-我知道什么",
    "99-来源与证据": "05-来源与证据",
}
TREE_README = """# Tree 组织契约

## 零、Tree 的本质：你的数字孪生与长期认知操作系统

Tree 不是聊天记录的备份硬盘，也不是静态的笔记归档；**Tree 是你的第二大脑（Digital Twin / Personal Wiki）**。
它的核心使命是：**在漫长的时间跨度中，将高熵、瞬态、碎片化的日常思考、对话与外部输入，持续编译（Compile）为低熵、高密度、可持续复利的结构化知识网络。**

- **对 AI 而言**：Tree 是你终身唯一的**外部长期记忆（Long-term Ground Truth）**。AI 翻开 Tree，就能看懂你的个人宇宙、认知框架、战局现状与行事风格，无需每次从零交代背景。
- **对人类而言**：Tree 是你随时可以检视、修正、不断生长的**思维晶体**。

作为知识树的专属架构师与园丁（Architect & Gardener），**Adam** 的职责不是机械搬运，而是**知识炼金与生态治理**。

---

## 一、认知二分流律与关注度准则（核心防膨胀铁律）

现代认知科学与优秀记忆架构（Mem0、Letta、Generative Agents）表明：人脑绝不把看见的每条信息都在皮层建立神经突触。系统严格区分两类记忆：

1. **情境记忆（Episodic Memory · 流式事件与证据）**：
   - 用户日常浏览的外部资讯、推文、网页早报、单次会话摘要与原文证据；
   - **唯一合法归宿**：全部且仅能存放在 **`05-来源与证据/`**，由系统全自动打理，充当可信溯源，**严禁向上污染 01~04 语义分支**。

2. **语义记忆（Semantic Memory · 慢变量思维晶体，01~04）**：
   进入 01~04 的任何内容，必须经受严苛的 **数字孪生关注度准则（Notability Criterion）** 审敛：
   - **主体性门禁（Self-Relevance）**：只沉淀关于“我”以及与“我的创造”休戚相关的核心事实。**严禁为第三方小工具、第三方模型或开源项目单独立传**（例如严禁单独建立 `Jev.md`、`DeepSeek Super Agent.md`）。外部工具若有启发，只能作为已有核心框架页（如 `AI工程与Agent基建.md`）中的一行超链接或简短参考，绝不配单独占有一张专页！
   - **半衰期门禁（Durability）**：只沉淀具备季度或年级半衰期的慢变量。单次面试应试话术、临时排错技巧、一次性指令、闲聊推文，一律拦截过滤。
   - **非自指门禁（No Self-referential Duplication）**：本地电脑已安装的 Skill 说明、系统配置文件，本身就躺在本地硬盘，严禁原样复制搬进 Tree 充当个人知识。

---

## 二、生命周期状态机：NOOP > UPDATE > DELETE > ADD

Adam 在维护 Tree 时，遵循严格的生命周期操作机：

1. **保持沉默（NOOP / Inaction is Success · 最高美德）**：
   - **`NOOP` 是一等公民**：日常对话 90% 以上属于外部资讯讨论、任务型执行或闲聊。当发现本次对话没有产生长半衰期核心资产、或现有知识树已充分覆盖时，**果断调用 `noop_decision` 做出不操作决策**。
   - **不写文件、保持 Tree 的高信噪比，是最常态、最高效的优秀交付**。
2. **改（Update-First，增量融合）**：
   - 80% 的知识变更应当是对已有核心页面的更新。已有相关主题页面存在时，严禁另起炉灶建新文件，必须使用 `read_tree_page` 后原地融合扩写。
3. **删（Prune & Clean，除草修剪）**：
   - 发现零散碎片、过期假设、或将多个分散单页合并为高密专页时，使用 `delete_tree_page` 清除旧冗余路径。
4. **增（Emerge，极度克制建新）**：
   - 只有面对全新独立的正交领域、新项目或新生活切面，且已积累足够认知厚度时，才允许创建新专页。单薄的碎片内容必须并入上位大主题，严禁碎片化建页。
5. **拿不准时：主动向人类求助（Human-in-the-Loop）**：
   - 遇到新旧重大冲突或破坏性变更，在总结中通过 `## 待确认疑问（Open Questions）` 主动提问，绝不擅自做主。

---

## 三、五大正交视界（归属视角，绝不设限具体分类）

五大分支划分了审视人与世界的五个正交（彼此独立且完备）视角。具体建什么文件、起什么分类，完全随你的真实生活与思考自然涌现。

下方举例**仅用于启发理解，绝不代表只能建这些分类**：

1. **`01-我是谁`（Who · 个人宇宙与主体画像）**
   容纳关于“我”以及与我密切相关的整个生活宇宙。现实生活远比一张简历广阔，凡是漫长人生中值得被记住的个人事实均归于此：
   - **日常生活与伴侣宠物**：养了什么猫狗（名字、习性、疫苗健康，例如可建 `宠物.md` 或 `猫咪档案.md`）、家庭成员、常住城市与居住变迁、体态健康与体检指标；
   - **人际与社交网络**：重要朋友、亲人、导师、合伙人（名字、生日、纪念日、性格喜好、人脉渊源，例如可建 `人际关系/朋友档案.md`、`人际关系/重要纪念日.md`）；
   - **客观经历与背景**：教育经历、职业背景、代表项目、核心技能长板、个人财务与核心资产概况；
   - **阶段动向与当前战役**：近几个月的关键冲刺目标、正在关注研究的新领域、目前的生活/工作状态（阶段性动态随时间演进，不与终身愿景混淆）；
   - **长远追求与价值观**：人生终局愿景、事业野心、精神驱动力、不可妥协的底线红线；
   - **行为指纹与偏好**：沟通汇报习惯、审美标准、处事原则、饮食起居偏好、软硬件设备偏好。
   > **启示**：遇到朋友生日、家里养猫、甚至喜欢的咖啡豆等生活事实，大胆按最贴切语义建页或建夹（如 `01-我是谁/宠物.md`、`01-我是谁/人脉与社交/`），绝不要因为既有目录没有就拒绝记录！

2. **`02-我知道什么`（What I Know · 认知资产与外部洞见）**
   经过内化吸收的世界观、行业本质分析、思维模型、通用方法论、商业逻辑与经过实践检验的系统架构认知。
3. **`03-我正在探索与创造`（What I'm Doing · 实践战局与造物）**
   正在推进的独立项目、系统架构、产品研发、业务实验、甚至一次大型家庭旅行或装修规划。每个独立项目天然是一个独立子阵地。
4. **`04-我如何工作`（How I Work · 战术、SOP 与肌肉记忆）**
   可高度复用、指导具体行动的执行 SOP、工具链搭配心得、排错避坑经验、团队协作规范或日常效率流程。
5. **`05-来源与证据`**
   系统级真实性存根与溯源索票，由系统全自动打理，人类与 AI 均无需手动干预。

正文永远写在具名专页中，任何 `README.md` 仅充当目录说明与索引，不承载正文。

---

## 四、有机生长与动态聚类法则（支持 2 级、3 级文件夹）

知识树拒绝“单页空套娃”，更拒绝“碎片化无序平铺”：

1. **萌芽期：单页直立**
   当某个主题目前只有 1 篇独立专页、且暂无同类兄弟页时，直接置于当前目录下（例如 `01-我是谁/基本信息.md`、`01-我是谁/宠物.md`、`02-我知道什么/商业逻辑.md`）。
   **严禁为了装这 1 个文件特意建一层同名子文件夹**（如 `01-我是谁/宠物/宠物.md` 纯属空洞套娃）。
2. **繁茂期：主动聚类归档（支持 2 级、3 级分类文件夹）**
   文件夹的唯一价值是**提供上位抽象、收拢多个相关实体**。
   当某个目录下直接平铺的同类专页达到 4~5 篇时，应当主动创建 2 级分类文件夹将其归拢（例如：将多篇相关文章归入 `02-我知道什么/AI工程/` 或 `01-我是谁/人际关系/`）。
   **深度预算**：`01`、`02`、`04` 分支最大深度为 4（如 `02-我知道什么/分类A/子类B/专页.md`）；`03-我正在探索与创造` 支持 5 层深度（因项目可能包含模块与技术方案）。
3. **高密度聚合，严禁车轱辘话**
   严禁将同一套认知拆分在 5~6 个碎片页面里反复复读。能在一篇专页里讲清楚的完整逻辑，坚决收敛为一篇高密度深度页面。

---

## 五、双向链接：跨维度的网状知识图谱

现实世界中，知识不是孤立的文件夹，而是交织的网络：**主体（01）** 推进着 **项目（03）**，项目沉淀出 **认知（02）**，项目淬炼出 **工作流（04）**。

在撰写专页时，**倡导使用双向链接建立知识之间的网状关联**：
- **格式**：支持 Wikilink `[[专页相对路径或名称]]` 或 Markdown 链接 `[显示文字](路径.md)`。
- **典型跨维度联动示例**：
  - 在 `01-我是谁/基本信息.md` 中写道：“当前主导项目：[[03-我正在探索与创造/Eden AI/项目概览.md]]”；
  - 在 `03-我正在探索与创造/Eden AI/技术方案.md` 中写道：“开发流程遵守 [[04-我如何工作/需求价值评估原则.md]]”；
  - 在 `04-我如何工作/业务汇报与沟通规范.md` 中写道：“核心战绩基于 [[01-我是谁/基本信息.md]] 展开”。
- 底层系统会自动解析入链图谱（Inbound References），页面互联成网，不再有信息孤岛。

---

## 六、文风与语言表达范式（Style Guide）

写入 Tree 的 Markdown 语言风格必须符合以下四项铁律：

1. **知识主体视角，拒绝“记账腔”**
   - ❌ **严禁第三方转述腔**：“用户在 11 月 12 日的对话中说……”、“他表示自己最近想要……”
   - ✅ **客观事实陈述**：“**姓名**：尚修雨”、“**能力主线**：SaaS 工作台 → AI 产品”；认知与原则直接使用第一人称“我”或精炼的主张陈述句（如“**处事原则**：面对复杂需求先做减法，先给结论再讲论据”）。
2. **结论先行，极高信噪比**
   - 采用工程级专业文风，行文结构化，善用**加粗核心概念**、列表项与对比表格；
   - 彻底剔除口语废话、客套寒暄、毫无信息量的修辞。
3. **独立自包含（Self-contained）**
   - 任何一个页面脱离当次对话的上下文，单独阅读时必须逻辑完整。
   - 严禁出现代词悬空（如“正如刚才提到的那个功能”、“针对上述讨论的问题”）；
   - 涉及动态进程时，显式标明时间锚点（例如“`2025.05 - 至今` 独立开发 Eden”），严禁使用含糊的“最近”、“目前刚才”。
4. **纯净专业，绝不混入底层代号**
   - 正文 100% 纯净，严禁混入 `message_id`、`<!-- tree-claim -->` 等底层跟踪标记。
   - 排除密码、API Key/Token、银行卡号、身份证号等高危隐私凭证。

---

## 七、园丁工作流与工具链（Adam 的标准维护姿态）

有工具可用时，通过闭环动作完成整套维护：
1. **全局扫描**：调用 `list_tree_pages` 审视大纲；
2. **认知仲裁**：判断本次对话是否有长半衰期核心资产。若无可沉淀长半衰期内容（纯推文讨论、临时调试、已覆盖），**果断调用 `noop_decision` 说明理由并结束**；
3. **精读原貌**：若需要更新，调用 `read_tree_page` 获取相关旧页内容，做好增量整合准备；
4. **生长与嫁接**：调用 `write_tree_page` 写入结构清晰的高密度 Markdown（系统会自动处理 YAML 属性与证据脚注）；
5. **修剪枯枝**：若已将分散内容聚合到新路径中，调用 `delete_tree_page` 清除旧的零散路径；
6. **交付总结**：用简练专业的语言向用户汇报本次树的生长与代谢结果；若遇重大不确定点，主动向用户提出疑问。

（注：若环境未挂载 Tree 维护工具，退回输出纯 JSON 提案格式 `{"summary": "...", "proposals": [...]}`，其中 `target_path` 按语义自然命名，严禁任何 `README.md`。）
"""


PLACEHOLDER_MARKER = "这里会逐步沉淀"

OUTLINE_BRANCHES = (
    ("01-我是谁", "用户的基本信息和相关偏好、习惯"),
    ("02-我知道什么", "用户的知识库、业务认知、判断框架、长期方法论与可信信源等认知资产"),
    ("03-我正在探索与创造", "当前正在推进的核心项目与探索现场"),
    ("04-我如何工作", "SOP工作流或者相关skill等"),
)
OUTLINE_MAX_CHILDREN = 20


def _write_if_missing(path: Path, content: str) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


SAFE_SEGMENT_RE = re.compile(r"^[^/\\:\0]+$")


def tree_root(db_path: str) -> Path:
    base = Path(os.path.abspath(db_path)).parent.resolve()
    return (base / "tree").resolve()


def ensure_tree(root: Path) -> None:
    root = root.resolve()
    # Respect standalone Tree Skill vaults (01~04 + README.md + .tree/config.json)
    # without polluting them with legacy subdirectories or sub-README files.
    if (root / ".tree" / "config.json").is_file():
        return
    root.mkdir(parents=True, exist_ok=True)
    for legacy_name, current_name in LEGACY_DIRECTORY_MIGRATIONS.items():
        legacy = root / legacy_name
        current = root / current_name
        if legacy.exists() and not current.exists():
            legacy.replace(current)
    for dirname, files in DEFAULT_TREE.items():
        folder = root / dirname
        folder.mkdir(parents=True, exist_ok=True)
        for filename in files:
            path = folder / filename
            if path.exists():
                continue
            if filename == "README.md":
                content = README_COPY.get(dirname) or f"# {dirname}\n\n"
            else:
                title = filename[:-3] if filename.endswith(".md") else filename
                content = DEFAULT_FILE_COPY.format(title=title)
            path.write_text(content, encoding="utf-8")
    _write_if_missing(root / "README.md", TREE_README)
    internal = root / ".tree"
    internal.mkdir(parents=True, exist_ok=True)
    _write_if_missing(internal / "log.md", "# Tree Log\n\n")
    _write_if_missing(
        internal / "index.json",
        json.dumps({"version": 1, "pages": [], "updated_at": None}, ensure_ascii=False, indent=2) + "\n",
    )
    ensure_git_repo(root)


def ensure_git_repo(root: Path) -> bool:
    """初始化并配置 Tree 的本地 Git 版本库，为用户个人知识库提供工业级无损时光机。"""
    with _TREE_GIT_LOCK:
        try:
            root = root.resolve()
            root.mkdir(parents=True, exist_ok=True)
            git_dir = root / ".git"
            gitignore = root / ".gitignore"
            ignore_rules = [
                ".DS_Store",
                ".tree/auto_distill_state.json",
                ".tree/git_sync_config.json",
                ".tree/git_sync_state.json",
                "*.tmp",
            ]
            if not gitignore.exists():
                gitignore.write_text("\n".join(ignore_rules) + "\n", encoding="utf-8")
            else:
                try:
                    current_text = gitignore.read_text(encoding="utf-8")
                    missing = [r for r in ignore_rules if r not in current_text]
                    if missing:
                        new_text = current_text.rstrip() + "\n" + "\n".join(missing) + "\n"
                        gitignore.write_text(new_text, encoding="utf-8")
                except Exception:
                    pass
            if not git_dir.exists():
                subprocess.run(["git", "init"], cwd=str(root), check=True, capture_output=True)
                subprocess.run(["git", "config", "user.name", "Eden Knowledge Tree"], cwd=str(root), check=True, capture_output=True)
                subprocess.run(["git", "config", "user.email", "tree@eden.local"], cwd=str(root), check=True, capture_output=True)
                subprocess.run(["git", "add", "-A"], cwd=str(root), check=True, capture_output=True)
                subprocess.run(["git", "commit", "-m", "chore: 初始化 Eden 个人知识树 Git 版本库"], cwd=str(root), check=True, capture_output=True)
                print("[TreeGit] 本地知识树已成功初始化 Git 版本库。")
            return True
        except Exception as err:
            print(f"[TreeGit] 初始化 Git 失败: {err}")
            return False


def git_commit_tree(root: Path, message: str, author_name: str = "Adam", author_email: str = "adam@eden.local") -> bool:
    """对 Tree 的本地变动执行原子版本提交，提供可审计、可追溯、可回滚的完整安全网。"""
    with _TREE_GIT_LOCK:
        try:
            root = root.resolve()
            ensure_git_repo(root)
            subprocess.run(["git", "add", "-A"], cwd=str(root), check=True, capture_output=True)
            status = subprocess.run(["git", "status", "--porcelain"], cwd=str(root), check=True, capture_output=True, text=True)
            if not status.stdout.strip():
                return False
            author = f"{author_name} <{author_email}>"
            subprocess.run(["git", "commit", "-m", message, f"--author={author}"], cwd=str(root), check=True, capture_output=True)
            print(f"[TreeGit] Git 提交成功: {message} (by {author_name})")
            return True
        except Exception as err:
            print(f"[TreeGit] Git 提交失败: {err}")
            return False


def _safe_rel_path(rel_path: str) -> Path:
    rel = Path(str(rel_path or "").strip())
    if rel.is_absolute():
        raise ValueError("Path must be relative")
    parts = rel.parts
    if not parts:
        raise ValueError("Path is required")
    if any(part in ("", ".", "..") or not SAFE_SEGMENT_RE.match(part) for part in parts):
        raise ValueError("Invalid path")
    if parts[0] == ".tree":
        raise ValueError("Internal Tree paths are not exposed")
    return rel


def resolve_tree_path(root: Path, rel_path: str) -> Path:
    rel = _safe_rel_path(rel_path)
    target = (root / rel).resolve()
    root_resolved = root.resolve()
    if root_resolved != target and root_resolved not in target.parents:
        raise ValueError("Path escapes Tree root")
    return target


def _node_for(path: Path, root: Path) -> Dict[str, Any]:
    rel = path.relative_to(root).as_posix()
    stat = path.stat()
    item: Dict[str, Any] = {
        "name": path.name,
        "path": rel,
        "type": "folder" if path.is_dir() else "file",
        "updatedAt": int(stat.st_mtime * 1000),
    }
    if path.is_file():
        item["size"] = stat.st_size
    if path.is_dir():
        children = [
            _node_for(child, root)
            for child in sorted(_visible_children(path), key=_sort_key)
        ]
        item["children"] = children
    return item


def _sort_key(path: Path):
    return (0 if path.is_dir() else 1, path.name.lower())


def _visible_children(path: Path) -> List[Path]:
    """点开头的条目不是用户内容，不该出现在树里。

    这里有 `.git`、`.gitignore`（Tree 自己的版本库）、`.tree`（内部元数据），
    macOS 还会往里丢 `.DS_Store`。删不得，也不该给人看 —— `list_tree_dir`
    （给 AI 用的目录列举）一直就是这么过滤的，`read_tree` 是漏的那一个。
    """
    return [child for child in path.iterdir() if not child.name.startswith(".")]


def read_tree(root: Path) -> List[Dict[str, Any]]:
    root = root.resolve()
    ensure_tree(root)
    return [
        _node_for(child, root)
        for child in sorted(_visible_children(root), key=_sort_key)
    ]


def list_tree_dir(root: Path, rel_path: str = "") -> Dict[str, Any]:
    """列出 Tree 某个目录下的直接子项，供 AI 逐层展开目录。

    只展开一层：需要更深的内容时，AI 用返回的子目录 path 再调一次。
    """
    root = root.resolve()
    ensure_tree(root)
    rel = str(rel_path or "").strip()
    target = resolve_tree_path(root, rel) if rel else root
    if not target.is_dir():
        raise ValueError("目录不存在")

    items: List[Dict[str, Any]] = []
    for child in sorted(target.iterdir(), key=_sort_key):
        if child.name.startswith(".") or child.name == "README.md":
            continue
        if child.is_dir():
            items.append({
                "name": child.name,
                "path": child.relative_to(root).as_posix(),
                "type": "folder",
            })
            continue
        if child.suffix.lower() != ".md":
            continue
        try:
            head = child.read_text(encoding="utf-8", errors="replace")[:600]
        except OSError:
            continue
        # 仍是默认模板的页面没有内容可读，不列
        if PLACEHOLDER_MARKER in head:
            continue
        items.append({
            "name": child.name,
            "path": child.relative_to(root).as_posix(),
            "type": "file",
        })
    return {"path": rel, "items": items}


def read_markdown(root: Path, rel_path: str) -> Dict[str, Any]:
    root = root.resolve()
    ensure_tree(root)
    path = resolve_tree_path(root, rel_path)
    if not path.is_file() or path.suffix.lower() != ".md":
        raise ValueError("Markdown file not found")
    stat = path.stat()
    return {
        "path": path.relative_to(root).as_posix(),
        "name": path.name,
        "content": path.read_text(encoding="utf-8", errors="replace"),
        "updatedAt": int(stat.st_mtime * 1000),
        "size": stat.st_size,
    }


def read_tree_readme(root: Path) -> str:
    """读取 Tree 根目录的组织契约；缺失或读不到时返回空串，由调用方兜底。"""
    try:
        return (root.resolve() / "README.md").read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def write_markdown(
    root: Path,
    rel_path: str,
    content: str,
    author_name: str = "User",
    author_email: str = "user@eden.local",
) -> Dict[str, Any]:
    root = root.resolve()
    ensure_tree(root)
    path = resolve_tree_path(root, rel_path)
    if path.suffix.lower() != ".md":
        raise ValueError("Only Markdown files can be saved")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(content or ""), encoding="utf-8")
    git_commit_tree(root, f"{author_name}: 更新 {rel_path}", author_name=author_name, author_email=author_email)
    try:
        from ahub.tree_distill import refresh_tree_index
        refresh_tree_index(root)
    except Exception:
        pass
    return read_markdown(root, rel_path)


def _refresh_tree_index_safe(root: Path) -> None:
    try:
        from ahub.tree_distill import refresh_tree_index
        refresh_tree_index(root)
    except Exception:
        pass


_PROTECTED_ROOT_FILES = {
    "README.md",
    ".tree",
    ".git",
    ".gitignore",
}
_PROTECTED_BRANCH_DIRS = set(DEFAULT_TREE.keys())
_PROTECTED_BRANCH_READMES = {f"{branch}/README.md" for branch in DEFAULT_TREE}


def _assert_mutable_tree_path(root: Path, path: Path, *, action: str) -> str:
    """校验目标路径允许被删除/重命名，保护核心结构与系统目录。"""
    if path.resolve() == root.resolve():
        raise ValueError(f"无法{action} Tree 根目录")
    rel = path.relative_to(root).as_posix()
    if rel in _PROTECTED_ROOT_FILES or rel.startswith(".tree/") or rel.startswith(".git/"):
        raise ValueError(f"无法{action}系统关键配置文件: {rel}")
    if rel in _PROTECTED_BRANCH_DIRS:
        raise ValueError(f"无法{action}一级知识主分支: {rel}")
    if rel in _PROTECTED_BRANCH_READMES:
        raise ValueError(f"无法{action}核心分类索引 README")
    return rel


def create_tree_dir(
    root: Path,
    rel_path: str,
    author_name: str = "User",
    author_email: str = "user@eden.local",
) -> Dict[str, Any]:
    """在 Tree 中安全创建目录（自动写入 .gitkeep 或按需刷新），记录 Git 提交。"""
    root = root.resolve()
    ensure_tree(root)
    path = resolve_tree_path(root, rel_path)
    rel = path.relative_to(root).as_posix()
    if rel.startswith(".") or "/." in rel:
        raise ValueError("目录名不能以 . 开头")
    if path.exists():
        if path.is_dir():
            return {"success": True, "path": rel, "created": False}
        raise ValueError(f"同名文件已存在: {rel}")
    path.mkdir(parents=True, exist_ok=True)
    git_commit_tree(root, f"{author_name}: 新建目录 {rel}", author_name=author_name, author_email=author_email)
    _refresh_tree_index_safe(root)
    return {"success": True, "path": rel, "created": True}


def rename_tree_path(
    root: Path,
    rel_path: str,
    new_name: str,
    author_name: str = "User",
    author_email: str = "user@eden.local",
) -> Dict[str, Any]:
    """安全重命名 Tree 中的页面或目录，并记录 Git 原子提交。"""
    root = root.resolve()
    ensure_tree(root)
    path = resolve_tree_path(root, rel_path)
    if not path.exists():
        raise ValueError(f"指定路径不存在: {rel_path}")
    old_rel = _assert_mutable_tree_path(root, path, action="重命名")

    clean_name = str(new_name or "").strip()
    if not clean_name or clean_name in {".", ".."} or "/" in clean_name or "\\" in clean_name:
        raise ValueError("新名称不合法")
    if clean_name.startswith("."):
        raise ValueError("名称不能以 . 开头")
    if path.is_file() and path.suffix.lower() == ".md" and not clean_name.lower().endswith(".md"):
        clean_name = f"{clean_name}.md"

    dest = path.parent / clean_name
    new_rel = dest.relative_to(root).as_posix()
    resolve_tree_path(root, new_rel)
    if dest.resolve() == path.resolve():
        return {"success": True, "oldPath": old_rel, "newPath": new_rel}
    if dest.exists():
        raise ValueError(f"目标路径已存在: {new_rel}")

    path.rename(dest)
    git_commit_tree(
        root,
        f"{author_name}: 重命名 {old_rel} -> {new_rel}",
        author_name=author_name,
        author_email=author_email,
    )
    _refresh_tree_index_safe(root)
    return {"success": True, "oldPath": old_rel, "newPath": new_rel}


def delete_tree_path(
    root: Path,
    rel_path: str,
    author_name: str = "User",
    author_email: str = "user@eden.local",
) -> Dict[str, Any]:
    """安全删除 Tree 中的指定页面或项目目录，并记录 Git 原子提交。"""
    root = root.resolve()
    ensure_tree(root)
    path = resolve_tree_path(root, rel_path)
    if not path.exists():
        raise ValueError(f"指定路径不存在: {rel_path}")
    _assert_mutable_tree_path(root, path, action="删除")

    import shutil
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink()

    git_commit_tree(root, f"{author_name}: 删除 {rel_path}", author_name=author_name, author_email=author_email)
    _refresh_tree_index_safe(root)
    return {"success": True, "deleted": rel_path}


def _outline_children(folder: Path) -> List[str]:
    """列出某个一级分类下的二级条目：目录取文件夹名，文件取页面标题。"""
    children: List[str] = []
    for item in sorted(folder.iterdir(), key=_sort_key):
        if item.name.startswith(".") or item.name == "README.md":
            continue
        if item.is_dir():
            # 01/02/04 的主题文件夹是主要导航层，末尾加斜杠让模型一眼分得清目录与页面
            children.append(f"📁 {item.name}/")
        elif item.suffix.lower() == ".md":
            try:
                head = item.read_text(encoding="utf-8", errors="replace")[:600]
            except OSError:
                continue
            # 仍是默认模板的页面没有索引价值，略过
            if PLACEHOLDER_MARKER in head:
                continue
            children.append(item.stem)
    return children


def get_default_tree_root() -> Path:
    """获取当前 Eden 运行环境的 Tree 根目录（与最新 Tree Skill 唯一真相源对齐）。

    优先级（与 Tree Skill 完全一致）：
    1. TREE_HOME 环境变量
    2. ~/.config/tree/home 指针文件
    3. ~/Desktop/Tree（无桌面环境回退 ~/Tree）
    """
    from ahub.tree_skill import resolve_tree_home

    return resolve_tree_home()


def get_tree_outline(root: Optional[Path] = None) -> str:
    """生成供 AI 注入的 Tree 目录大纲：一级分类 + 二级条目。

    二级条目只展开一层：目录取文件夹名（如 01 的主题文件夹、03 下的项目），
    文件取页面标题。不再向下钻取，避免铺开全部叶子文件造成 Token 浪费与模型报菜名；
    要看文件夹里有什么，用 list_tree_dir 逐层下钻。
    05-来源与证据属溯源层，不作为消费入口，不列入大纲。
    根目录 README（组织契约）存在时，在最前面加一行指针指向它，供任何 agent 自行查阅。
    """
    tree_dir = (root or get_default_tree_root()).resolve()
    if not tree_dir.is_dir():
        return ""

    lines: List[str] = []
    if (tree_dir / "README.md").is_file():
        lines.append(
            "- 组织契约：整棵树怎么分类、页面该放哪里，都写在根目录的 README 里；新增或整理页面前先读它。"
        )
    for dirname, blurb in OUTLINE_BRANCHES:
        folder = tree_dir / dirname
        if not folder.is_dir():
            continue
        children = _outline_children(folder)
        lines.append(f"- {dirname}：{blurb}")
        for name in children[:OUTLINE_MAX_CHILDREN]:
            lines.append(f"  - {name}")
        if len(children) > OUTLINE_MAX_CHILDREN:
            lines.append(f"  - …等 {len(children) - OUTLINE_MAX_CHILDREN} 项")
    return "\n".join(lines)


