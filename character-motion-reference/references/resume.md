# 批量制作与续做

讨论或简单单姿势无需清单。复杂动作单格、一图多格、短序列也由助手维护项目 JSON。能独立验证、一起更新的成果归为一项，不同角色、招式和确认点分开，避免改一根飘带就使全部动作失效。需求变更另见「中途变更」。

在项目 JSON 中增加 `tasks`。下例在等待用户确认概念图。路径相对项目目录，禁用链接、目录穿越和网络路径。

~~~json
{
  "tasks": [
    {"id":"look","name":"人物概念图","motionStage":"concept","state":"review","files":["art/M01.png"]},
    {"id":"check","name":"三维试摆检查","motionStage":"preflight","depends":["look"],"state":"todo","requiresGrip":true,"requires3D":true},
    {"id":"draw","name":"动作出图","motionStage":"batch","depends":["check"],"state":"todo","requires3D":true}
  ]
}
~~~

在技能目录用 Python 3.9+ 运行 `python scripts/resume.py 项目路径/project.json`。脚本读取本地文件计算 SHA-256，向标准输出打印 JSON。它不解码图片、不修改清单、不发起或跟踪任务，也不代替用户确认。在脚本目录可用 `from resume import assess`，调用 `assess(project, root)["progress"]` 获取含 name、status、note 的列表。

## 造型确认与批量检查

批量任务由助手填写 `motionStage`，按角色、装备与动作分别建依赖。旧清单续做先补上相应阶段并核实依据，不按任务名猜测。脚本核验记录和文件一致性，不能自行判断用户意图或识别图中的关节。

1. **concept**　新角色先登记独立 M01，出图后记 `review` 并展示。用户明确选定当前实图才记 `approved`，在 `confirmation` 简记确认依据，`files` 只留选定的一张图并保存校验值。其他候选保留在素材库。已有角色可记录用户指定沿用的原图及依据。脚本只核对 PNG、JPEG 或 WebP 文件头及校验值，其他格式保留源文件并登记可展示的对应预览。代选、文件存在或 `done` 均不算确认。
2. **preflight**　直接依赖对应的 concept。造型确认后才试摆并做[批量前检查](action-design.md#批量出图前的检查)。`files` 只列本次试摆或检查记录，至少一份。空文件或母图副本不能充当证据。`basis` 简记检查的姿势、视角及判断依据。骨骼关节通过记 `joints:"pass"`。持械或有抓握时设 `requiresGrip:true`，`grip` 也须为 `pass`。无握持时明确设为 `false` 且 `grip` 为 `n/a`。未通过记 `fail`，待核记 `pending`，先补证或返修。全部适用项通过才记 `done`，无需用户再次批准。
3. **batch**　直接依赖本批所有适用的 preflight。仅当本批为 `ready` 且仍在授权范围才提交。关联文件、装备、机位或姿势变化要标记受影响项并复查。

每个 preflight 都须明确 `requires3D`。复杂动作的检查与出图项都设为 `true`，按[三维流程](previs.md)生成含 `simulation` 索引的受检清单，另需 `continuity:"pass"`。简单任务才可设为 `false`。旧清单没有分类时先核实，不能仅补个通过标记。检查和生图按同一段预演组织，多个独立动作分开建项。

各阶段的 `files` 只填自身文件。脚本为检查记录自动计入所选造型图，为成品自动计入对应检查与造型图。保存整组校验值，切换造型或更换试摆后不沿用旧结论。

## 如何记录

- 未开始记 `todo`，已核实失败且允许重做记 `retry`。前置项均可复用才进入 `ready`。发现同名文件先核实，不盲目覆盖。
- 提交前记 `running`、尝试标识和预期输出。中断且结果不明记 `unknown`。两者都进入 `verify`，先查服务返回、落地文件或原任务记录，避免重复生图。
- 运行检查，将 `fingerprints[任务ID]` 的路径到哈希映射存入该项 `fingerprint`。保存实际样本、选择依据和适用范围。普通待选节点设 `gate:true`，样图路径写入 `files` 并记 `review`。明确委托的普通选项可记 `delegated`，不适用于 concept 或 preflight。
- 常规成品验收合格记 `done`，同样保存文件和哈希。缺校验记录时按 `verify` 核实原件后再记入当前哈希。哈希匹配只证明字节未变，不能代替视觉和动作验收。

## 中途变更

1. 区分角色共享能力与本招例外。时间、接触、装备或遮挡变化就重推相关风险，按[动作规划](adaptive.md)复算受影响区间和邻拍。比例、机位、道具尺寸或关键姿势变更使相关投影比较失效。如换剑柄长度，复查取剑、合握、挥砍、回防与衔接，保留无关造型图。复查不扩大交付范围。
2. 运行 `python scripts/resume.py 项目路径/project.json --changed check`。`affected` 列出本项及下游（此例为 check 和 draw），不影响已确认的 look。也可在项目顶层维护 `changed` 数组。命令行不保存变更，助手须写回影响范围与待复查标记，不能只换上游哈希就沿用下游确认。
3. 核对 `verify`，复查 `outdated`，等待 `review`，跳过 `blocked`。可复用图片仍需核对检测时刻。检查设定与取证文件分开记录，不自动沿用旧结论。需修改的项保留旧记录，新版转回 `todo`，换用新输出路径。
4. 各项复查后解除对应变更标记。每轮更新清单后重跑脚本刷新进度。仅将 `reusable` 中符合本次设定的成果映射到规划脚本的 `--done` 编号。
