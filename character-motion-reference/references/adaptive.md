# 按动作分配工作

新角色在用户确认 M01 前不配置或拆解动作。如需规划本轮概念图，只用 `python scripts/plan.py --prepare --ids M01`。已有造型后，单格、提示词和短样选准关键时刻与来去即可。整招或批量用[规划器](../scripts/plan.py)。已有配置直接看「一次规划」，有轨迹再读最后一节。

`render` 是候选画布，`preflight` 和 `--require-checks` 只核对设计信息。实际批量提交前另做[关节与握持检查](action-design.md#批量出图前的检查)，按[续做清单](resume.md)记录结论。不能把排程结果或 `--done M01` 当作用户确认或实图通过。

复杂动作在动作配置顶层设 `requires3D:true`。规划器也会根据动作类型、负载、支撑变化、交接、撞击、联动和移动参照标出需要模拟的视图。查看 `--prepare` 返回的 `workflow.simulationViews`，按[三维流程](previs.md)逐项对应时刻和机位。遗漏的复杂情形由助手补标。局部选择只减少输出，不省略判断接触所需的相邻运动。预演提取的图不计入正式生图次数。

## 分段与复用

先按[动作设计](action-design.md)推演整段，再标出转折、承重与交接，同时发生的事合成一拍。

- 缺了会改变含义或破坏约束的姿势列为关键帧。两端都对、中途可能走错就加过渡试摆。静止只留时长。循环排含左右差异的完整周期，另查接缝。重复时只重排变化段。
- 主机位看清受力和轮廓。有深度、遮挡或细部接触歧义才补视角或特写。快速、近距离、移动参照加密检测。机位、播放帧率和静止时长本身不增加难度。
- 按角色版本、装备、事件、机位和分辨率核对已有图，合格才复用。概览不当独立高清图。配置放在项目内，明确要求永久扩展才写入技能。新增动作不重排基础 98 项，同一动作沿用编号，变体加后缀。
- 粗摆后复看最早偏差，能删掉而不改变轨迹、接触、意图和时序的过渡可合并。锁定项保留。新增的试摆点不自动加图，确需单画时在原序列插入如 `03A` 的事件，复算并遵守预算。

## 正式动作配置

按需借结构，判据另推。自动机位与静持见 [眨眼](blink.json)，交接见 [轻放重箱](../actions/lift-box.json)，持械见 [横斩](../actions/greatsword-slash.json) 或 [后跳居合](../actions/backstep-iai.json)。横斩不默认拔剑，明确从背挂起手才脱扣。

1. 动作写 `id`（大写字母起头，可含数字和连字符）、`name`、可选 `kind`、`invariants`（全程不变条件）和按播放顺序的 `events`。每拍写 `id`（两三位数字，可加大写字母）、`name`、`pose`（可见状态）、`drive`（谁带动）。配置写 `BACKSTEP-IAI`，脚本自动加 `X-`，第 05 拍右侧图为 `X-BACKSTEP-IAI-05-R`。
2. 在 `motion` 写 `intent`（要看懂的结果）、`setup`（场景及起止关系）和 `anchors`（决定性事件的 id，最重要的排第一）。已定时填正数 `fps` 与各事件严格递增的非负帧号 `f`，未定时整组省略。循环用 `loop: true`，已定周期用正整数 `cycle_frames`，如 24 fps 下两秒填 48，不重复首姿。在 setup 说明每圈位移和支点变化。
3. `motion.spans` 按需写始终成立的 `rule`，比如一段时间保持握点。另用 `motion.checks` 写本次风险，逐条填唯一的 `name`、`basis`（具体起因）、`failure`（会怎样错）、`design`（提前怎么防）、`test`（凭什么判断）。两种区间都用事件 id 的 `from` 和 `through`，含首尾。可以重叠，同一时刻两值相同，循环可跨圈。覆盖所有事件与过渡，不用计划或求解输入代替证据。
4. 整招用 `motion.continuity` 写一次[动势](continuity.md)。`entry` 来势、`path` 传力与路线、`brake` 制动或传递、`exit` 去向。持械、负重加 `load` 写握法和质量分布的影响。要测三维轨迹就预填 `watch`，规划阶段只写测什么，实测再提供规则和数据，见[测量](measure.md)的「全程实测」。

### 每拍只写需要的差异

- `changes` 标这一刻的变化，选 `contact` 接触、`release` 分离、`support` 换支撑、`handoff` 交接、`impact` 冲击、`reverse` 反向、`extreme` 极值、`beat` 表演转折、`stop` 制动。
- `incoming` 标上一拍到这里的路径，选 `arc` 绕行、`fast` 快速、`tight` 窄间隙、`moving` 移动参照、`coupled` 联动、`hidden` 遮挡、`fine` 细部、`uncertain` 待试摆。两项用不重复的数组，按实际情况填。非循环首拍无来段，循环首拍的来段跨接缝。
- **关键、复杂或受约束的事件**明确写 `pose`、`drive` 和完整的 `staging`，包括处在 `spans` 内的静持。用 `basis` 说明该拍依据，`show` 补充镜头中必须读到的关系，`build` 给出具体摆法，`avoid` 说明误读。四项均为非空文字，例如双手握对后仍要看清两条前臂朝不同方向发力。
- **普通过渡**已明确 `incoming: []` 或 `["arc"]`、无新状态、无持续约束、无指定单拍机位，且不紧邻接触切换或复杂转出时，可只写 `staging: {"avoid":"肘部抢先反折"}`。须有有效区间检查。脚本从检查的依据、姿势和驱动还原其余三项。若这三处无法表达完整摆法，仍写全。
- **纯静持**独用 `incoming: ["hold"]`，非首拍、非锚点、无独立单拍检查或持续约束时，可省略 `pose` 和 `drive`，仅在 `staging` 写本段的 `avoid`。继承前拍最终姿势，保持而不重放动作。仍要覆盖检查。若衣物还在摆、承重或镜头要求变了，按真实变化另排。不能为通过简写校验删去风险。

~~~json
{"id":"02","name":"准备闭眼","f":24,"incoming":["hold"],"staging":{"avoid":"提前眯眼"}}
~~~

### 选机位

`kind` 只是备选机位的顺序。R 右侧、L 左侧、F 正面、B 背面、Q 右前、P 左前、H 斜俯，按角色自身判断。斜角按可读性选择，俯视辅助看轨迹，不和正交侧面共地线测量。

|类型|默认顺序|最容易遗漏的关系|
|---|---|---|
|travel 走跑急停|RF|脚底滚动、步宽与髋部制动|
|jump 跳跃翻滚|RQ|离地净空、头颈收拢和着地部位|
|lateral 横移|FQ|外侧脚承重、交叉腿遮挡|
|sweep 横斩旋转|QFH|肩胯反扭、支点脚和剑尖弧线|
|draw 拔出收纳|BQR|脱扣、过肩与手的接管|
|weapon 持械|QRF|握距、作用面和肘腕，突刺避免只沿剑轴看|
|contact 攀爬推拉|RQ|手掌、鞋底与受力切换|
|detail 局部表演|FQ|眼、嘴和手指的可辨识度|
|general 其他|QR|空间关系和主要方向|

未锁机位省略 `views`。左手主导可设 `lead: "left"` 让默认 R、Q 换为 L、P，文字方向同步调整，装备所属侧不反转。指定机位用如 `"RQ"` 的字符串，动作级写一次，事件级只写例外。动作级机位不会给静持重复排图。换机位不改空间姿势，不用视角掩盖偏差。

## 一次规划

在技能目录用可用的 Python 3.9+（系统命令不可用时查内置运行时）。路径换成项目文件。命令只打印计划，不生图或改动画。

~~~text
python scripts/plan.py --prepare --brief --require-continuity --action actions/backstep-iai.json > plan.json
python scripts/plan_read.py plan.json --event X-BACKSTEP-IAI-05-R
~~~

- **定姿势前。** `--require-continuity` 检查整招设计与跨拍覆盖。旧稿先换成 `--continuity`，看 `allocations[].continuity` 的 `joins`（按拍号合并提示）与 `gaps`（检查空档）补设计。写了 `motion.continuity` 会自动推导。`proposed` 表示待设计，`planned` 表示待验证。另见[长柄锤落空](hammer.json)。
- **范围。** `--prepare` 分配并校验摆法与风险覆盖。先读 `workflow` 的 `scope`、`steps` 和各招 `focus`（复查区间与去重时刻数）。`--mode preview` 取首选锚点附近至多三拍各一格。`--ids X-BACKSTEP-IAI-05-R` 只排该格。两者复查实际邻段，跨过沿用姿势的静持。改动外溢就扩查，重交仍限授权。只限图数时保留全招检查，包括没分到图的事件。
- **读姿势。** `--brief` 只折叠长计划里的相同描述。按 `actions` 中的 `preflight` 先看相关锚点，再看待做事件。用第二条[命令](../scripts/plan_read.py)展开队列中的事件或视图。读 `event.staging`、`event.rules` 与事件前后的 `before`、`after`。`checks` 给出相关判据的完整区间，`windows` 给本拍复查区间。邻拍只供参考，`cycle_shift` 为 −1 或 1 时计入相应周期位移。省略 `--event` 还原完整计划。遇到冲突先核对原文，改源配置后重排。
- **预算。** `allocations[].counts` 依次看 `keyframes` 关键帧、`breakdowns` 过渡（含 `role=breakdown` 的已有事件，别重复相加）、`holds` 静持、`recommended_views` 建议格、`views` 已选格、`images` 新画布、`samples` 检测时刻。全队列 `--max-images` 限新增，`--max-views` 限含复用的格数，均可为零。独立原图用 `--mode separate`，已核实项用 `--done`，暂缓看 `omitted`。只做 `render` 中已获授权的任务。
- **检测。** `detection.bands` 给目标 `hz`、排程最低频率 `actual_hz` 和原因。`--max-samples` 限每招采样点，`--max-hz` 限设备频率。查动作与检测两层 `warnings`，强制时刻冲突或 `sufficient` 为假时标明缺口再调。按 [共用采样](measure.md) 从实际输出复核。`planned` 只表示待验证。展示排期用 [排程页面](../scripts/plan_view.py) `python scripts/plan_view.py plan.json preview.html`，看样仍给实际图或试播。

旧工具需要全量时省略 `--brief`。`--adaptive`、`--require-staging`、`--require-checks` 仍可单用，短样另加后两项会校验整招对应要求。含变化、来段、continuity 或 probes 的文件自动分配，未标注的旧文件默认沿用清单，正式重排前补推变化。

## 有试摆轨迹后

选能回答本次问题的真实位置点。例 `motion.probes` 为 `[{"points":["cuff","desk"],"step":0.015,"error":0.008}]`，假设检测的最大相对位移 15 毫米，补姿势的线性插值容差 8 毫米。依据实际尺寸与净空推导，旋转道具要看边缘。命令追加 `--samples observed.json`，一次只接一招。输入同一时间轴的米制数组 `[{"f":0,"p":{"cuff":[0,1,0],"desk":[0,0.9,0]}}]`，覆盖起点、途中和终点。

观测相对速度除以步长可上调检测频率。先在路径偏离两端时间插值最大处提议补姿势，再复查余段。平移抵消，旋转参照按需要先转到局部坐标。缺测处不补造证据，观测之间仍可能漏掉峰值。

初排值可调整。未定时以 60 fps 估计，普通、快速、静持分别按 0.2、0.1、0.5 秒试排，定时后重算。初摆在可用整数帧中增补 0 到 3 个过渡，实测可增加候选。静持每秒查 4 次，其余按风险分 60、120、240、480、960 次。长段的接触加密集中在前后约 75 毫秒。
