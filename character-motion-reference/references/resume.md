# 大批量任务的进度与续做

一次问答或单图无需清单。批量制作由助手维护项目 JSON。能独立验证、一起更新的成果归为一项，不同角色、招式和确认点分开，避免改一根飘带就使全部动作失效。已有清单且需求变了，直接看「中途变更」。

在项目 JSON 中增加 `tasks`。下面的外观样图正等用户选择。路径相对该 JSON 所在的本地项目目录，禁用链接、目录穿越和网络路径。

~~~json
{
  "tasks": [
    {"id":"look","name":"外观样图","gate":true,"state":"review","files":["art/look.png"]},
    {"id":"model","name":"建模参考","depends":["look"],"state":"todo"},
    {"id":"roll","name":"翻滚样片","depends":["look"],"gate":true,"state":"todo"},
    {"id":"roll-full","name":"翻滚分解","depends":["roll"],"state":"todo"}
  ]
}
~~~

在技能目录用 Python 3.9+ 运行 `python scripts/resume.py 项目路径/project.json`。脚本读取本地文件计算 SHA-256，向标准输出打印 JSON。它不解码图片、不修改清单、不发起或跟踪任务，也不代替用户确认。在脚本目录可用 `from resume import assess`，调用 `assess(project, root)["progress"]` 获取含 name、status、note 的列表。

## 如何记录

- 未开始记 `todo`，已核实失败且允许重做记 `retry`。前置项均可复用才进入 `ready`。发现同名文件先核实，不盲目覆盖。
- 提交前记 `running`、尝试标识和预期输出。中断且结果不明记 `unknown`。两者都进入 `verify`，先查服务返回、落地文件或原任务记录，避免重复生图。
- 待选节点设 `gate:true`。把样图路径写入 `files` 并记 `review`。运行检查，将 `fingerprints[任务ID]` 的路径到哈希映射存入该项 `fingerprint`。保存用户实际看到的样本、选择依据和适用范围。展示并获认可后才记 `approved`，`done` 不能代替确认。明确委托选择或跳过确认才记 `delegated`，此时无样图的确认节点可省略文件。
- 常规成品验收合格记 `done`，同样保存文件和哈希。缺校验记录时按 `verify` 核实原件后再记入当前哈希。哈希匹配只证明字节未变，不能代替视觉和动作验收。

## 中途变更

1. 区分角色共享能力与本招例外。时间、接触、装备或遮挡变化就重推相关风险，按[动作规划](adaptive.md)复算受影响区间和邻拍。比例、机位、道具尺寸或关键姿势变更使相关投影比较失效。如换剑柄长度，复查取剑、合握、挥砍、回防与衔接，保留无关造型图。复查不扩大交付范围。
2. 运行 `python scripts/resume.py 项目路径/project.json --changed roll`。`affected` 列出本项及下游（此例为 roll 和 roll-full），独立的 model 保留原状态。也可在项目顶层维护 `changed` 数组。命令行不保存变更，助手须写回影响范围与待复查标记，不能只换上游哈希就沿用下游确认。
3. 核对 `verify`，复查 `outdated`，等待 `review`，跳过 `blocked`。可复用图片仍需核对检测时刻。检查设定与取证文件分开记录，不自动沿用旧结论。需修改的项保留旧记录，新版转回 `todo`，换用新输出路径。
4. 各项复查后解除对应变更标记。每轮更新清单后重跑脚本刷新进度。仅将 `reusable` 中符合本次设定的成果映射到规划脚本的 `--done` 编号。
