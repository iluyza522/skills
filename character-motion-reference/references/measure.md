# 姿势与轨迹测量

无可信坐标只按[动作设计](action-design.md)目视推演，不猜点或报分。支撑腿角度看[姿势](#姿势)，滑脚看[连续轨迹](#连续轨迹)。多项、有排程或返修读[共用采样](#共用采样)。由助手处理命令与数据。

## 共同取证

1. 试摆前按原画、表演意图、物体尺寸和时长定目标。记下事件、机位、角色侧别、点位来源和误差范围。原画标点有误差，容差只适用于该构图和尺度。换手、变向或条件改变时分段设定，不能迁就成品反调阈值。
2. 粗摆到成品沿用同一设计。按[排程](adaptive.md)取两端及其间全部指定时刻，含亚帧。缺帧、被挡、采样不足标未核实，禁止用邻帧、插值或目标补证。
3. 找最早的偏离，先核对时刻、镜头、左右和点的定义。区分末端与上游问题，保住有效接触，调整关节和躯干后连前后拍复测。脚本只比坐标，不能识图、求解骨架或判遮挡碰撞。采样间的反向或穿透可能漏掉，快速变化处加密实测，回主画面检查真实衣袖、装备和接触面。骨架投影与预演不能证明实模效果。

在项目里将设计和采样分存为 JSON 文件。设计对象写 `name`、`basis`（依据与坐标约定）、严格递增的非空帧号数组 `frames` 和非空数组 `rules`，另按下文加字段。每条规则写唯一的 `name`、`kind`、有序点名数组 `points`，每对点名不同。范围用 `min`、`max` 至少一个，含边界。

采样文件是数组，如 `[{"f":27,"p":{"base":[10,703,2],"target":[10,700,2]}}]` 只含一帧。每个指定帧号 `f` 对应一份点集 `p`，统一坐标、单位、尺度和点名。R/L 按角色自身区分。持剑三维片段测 `wristR` 须有独立且不重合的 `palmR`，左侧同理。旧握点不能充当腕骨。`edge` 是刃向，测切入另取实际刃口点，见[武器接触](contact.md)。新道具避开武器保留名。

在技能目录用 Python 3.9+，换成项目路径。命令只打印 JSON。没给采样时 `planned` 为计划。实测看 `results` 的 `value` 或 `reason`。先报 `revise`（偏离），再报 `unverified`（缺证），`met` 仅指所列测量满足。计划或满足返回 0，偏离或缺证返回 1，输入错返回 2。

## 姿势

用[双臂模板](../assets/arm-example.json)试第 24 帧。两肩到两掌的连线即使交叉，右上臂仍可能没有斜压，左前臂也可能没向柄尾收回。分段对照原画可见的袖口与护腕，别把袖口当腕骨。镜头前出拳时，投影缩短可能正合意图。

~~~text
python scripts/pose_check.py assets/arm-example.json
python scripts/pose_check.py assets/arm-example.json 项目/姿势采样.json
~~~

设计加 `camera`，与参考画面和阈值的投影一致。

- `"image"` 用二维 `[x,y]`，右、下为正。透视镜头取实际相机投影后的二维点。
- 三维点用 `[x,y,z]`。可直接读[预演片段](player.md)，用 `[80,7]` 这样的固定方位角和俯角（度）。其他正交镜头用采样坐标中的画面右、上两个正交单位向量，如 `{"right":[1,0,0],"up":[0,1,0]}`。

|kind|按点序测量|规则参数|
|---|---|---|
|direction|画面 A→B 与目标的夹角偏差|非零 `toward` 数组 [向右,向下]，`max_degrees` ≥0 且 <180|
|projection|AB 投影长度除以三维实长|仅三维，范围在 0 到 1 内|
|ratio|画面 AB 长度除以 CD 长度|非负范围|
|cross|画面线段 AB 与 CD 的内部是否相交|四点名互异，`expected` 为布尔值|

方向退化、分母为零或相切、共线等无法判清时保留未核实。若只看原画中从右肘到袖口的走向，可将模板改为 `"camera":"image"`，按本镜头重写依据和规则。例如要求袖口在肘的右下方，且接近对角线，`rules` 可只留下面这条。

~~~json
{"name":"右肘到袖口","kind":"direction","points":["elbowR","cuffR"],"toward":[1,1],"max_degrees":20}
~~~

## 连续轨迹

设计加 `unit`。用 `m`、`cm`、`mm` 时取三维点，用 `px` 时取二维像素点，只能说明画面运动。除扭转外每条用两点 A、B 和范围。

- `distance` 量两点距离。`offset` 量 A 减 B 在 `axis` 上的有符号分量，轴用 `x`、`y` 或 `z`，二维限前两者。
- `drift` 量 A 减 B 的向量相对首个指定帧变化了多远。查滑脚先另核首帧落点。平台转动时把两点都转到平台局部坐标再测。`distance` 和 `drift` 只用非负范围。
- `rate` 指定 `axis`，量相邻指定帧的 `offset` 之差除以间隔秒数，设计须有正帧率 `fps`。它和 `drift` 至少要两帧，从第二帧起报告，`from` 标明起算帧，缺帧不跳算。

把杯子轻放在升降台上，量杯底中心相对台面落点的高度。假设每帧最多靠近 1 毫米，不回弹、不低于台面。把下例存为项目内的 `缓降.json`。

~~~json
{
  "name":"杯子接近升降台","basis":"世界 Y 向上，每帧最多靠近 1 毫米",
  "unit":"mm","fps":30,"frames":[27,28,29,30],
  "rules":[
    {"name":"缓降","kind":"rate","points":["base","target"],"axis":"y","min":-30,"max":0},
    {"name":"高度","kind":"offset","points":["base","target"],"axis":"y","min":0}
  ]
}
~~~

~~~text
python scripts/track_check.py 项目/缓降.json
python scripts/track_check.py 项目/缓降.json 项目/轨迹采样.json
~~~

悬停也能满足这两项。另用 `"frames":[30]` 和单条规则 `{"name":"落位","kind":"distance","points":["base","target"],"max":0.5}` 查末帧是否落在 0.5 毫米内，再看杯底边缘、手指和松手时机。

### 动势

以下轨迹规则填 `fps` 和非负范围。`context` 给出所有依赖时刻，按实际秒数处理非等距采样。点是实体位置，方向向量不能直接当作第三点。

|想知道什么|`kind` 与点|所需时刻与单位|
|---|---|---|
|远端能否刹住、突然改向或抖动|`speed`、`acceleration`、`jerk` 分别量 A−B 的速度、加速度和加加速度向量的模|2、3、4 个时刻，长度单位除以秒、秒²、秒³|
|轨迹会不会突然拐弯|`turn_rate` 量 A−B 两段速度方向的夹角除以两段中点时间差。按位置精度选正数 `min_speed`，低于它或零速待核|3 个，度/秒|
|物体是否突然换面|`axis_rate` 量 A→B 轴线的转速。`axis_acceleration` 量相邻两段最小旋转的角速度向量之差除以中点时间差的模，限三维|2 或 3 个，度/秒或度/秒²|
|刃面是否在长轴不变时翻转|`twist_rate` 用 `[A,B,C]`，C 在实体侧面。扣除 A→B 轴的最小摆转后，量绕轴的扭转速率|2 个三维时刻，度/秒|

俯视方位另给 `axis_rate` 三维单位法线 `normal`，可用 `min_projection` 指定投影长度与轴长的最低比值（0 至 1）。投影过短或方向不唯一标待核。幅值不含左右正负，快到可能漏掉整圈时加密，必要时用已知转轴保留有符号圈数。高阶差分对噪声敏感，换步长复核。数值阈值来自本次表演、尺寸和采样精度，不能套用万能限速。

### 全程实测

在[整招计划](adaptive.md)中，`motion.continuity.watch` 绑定需要取证的 `check`、`kind` 和有序 `points`，按需加 `hz` 提高该区间采样下限。用 `acceleration`、`axis_acceleration`、`turn_rate` 或 `jerk` 跨过每个交接点，覆盖首尾。最简是一条贯穿全程的检查。循环从首拍测至下一圈第二拍，在对应 `motion.checks` 项加 `"next_cycle":true`。首圈、接缝、下一圈各取真实数据。预先标出冲击，按需叠加局部检查。

以[锤头](hammer.json)为例，试摆前若已确定全程锤轴角加速度上限为 5000 度/秒²，可给下文 `tests` 加入这一项。仅示范格式，单独这项无法证明全招或每个检查均合格。

~~~json
{"check":"锤头随动","rules":[{"name":"换向","kind":"axis_acceleration","points":["grip","head"],"max":5000}]}
~~~

每个 `watch` 需同名检查、同种规则、相同点序和有效 `max`，覆盖该检查所有时刻。看 `continuity.status`、`pending` 与 `reasons`。启用动势规划后，未绑定规则、仅有投影或缺样不能判全程满足。普通检查仍独立计数。局部结果只对 `scope` 内有效，整招另用 `--full`。

## 共用采样

只核单帧或单项时，直接用上面的模板和采样数组。有多项检查或要按排程复测时用[批量测量](../scripts/measure.py)。以下路径换成项目文件。

~~~text
python scripts/measure.py plan.json
python scripts/measure.py plan.json tests.json
python scripts/measure.py plan.json tests.json points.json > report.json
python scripts/measure.py --summary report.json
~~~

1. 读 `--prepare` 完整或精简计划，按 `windows` 合并 `detection.frames`。多招指定如 `--action BACKSTEP-IAI`。单格或短样跟随 `focus`，只限图数仍查全招。区间含 `start` 和 `end`。`wrap` 末点已移至下一圈，按实际位移取样，接缝 `seam_frame` 独立实测一次。加 `--full` 扩查整招，不增加出图。
2. `tests.json` 中 `check` 对应动作检查名。沿用上面的规则，带 `camera` 测姿势，否则测轨迹。默认用该检查全部时刻，`frames` 只筛选重点。多项同属一条检查时分别命名。下例只查切入一刻的右上臂，不能证明双臂都对。

~~~json
{
  "source":{"action":"BACKSTEP-IAI","version":"试摆2","fps":60,"space":"世界Y向上","unit":"m","armed":true},
  "tests":[{"check":"交叠的来向","frames":[24],"camera":[80,7],
    "rules":[{"name":"右臂下压","kind":"direction","points":["shoulderR","elbowR"],"toward":[1,0.8],"max_degrees":20}]}]
}
~~~

3. 第二条列出要取的 `frames` 和额外 `support`。动态规则保留所有前后依赖，漂移保留原起点，改起点复核受影响全段。按真实来源核准 `source`，持剑加 `armed:true`。`points.json` 用相同 `source` 和 `samples` 数组。版本、点位定义、单位、坐标空间或像素机位不同就分开。
4. 同版补测在第三条重定向前加 `--previous 旧报告.json`，仍传当前点集。来源、相关帧、判据和机位一致才复用。换版或旧报告损坏就重算，保留旧报告，另存新结果。
5. 第四条按规则汇总数量、首处偏差、缺证和动态峰值 `peak`。查 `pending` 未完整测量的检查与 `warnings`。`sufficient` 只指计划密度。摘要中 `missing` 缺样，`sampled_without_rule` 有样无判据，另看 `missing_support`。完整报告的 `uncovered` 无判据时刻可能也缺样，不能与缺帧相加。数值合格仍须看真实画面。

## 接入工作台

在[工作台](studio.md)清单的 `clips[]` 中用 `poseChecks` 和 `trackChecks` 分别列出项目内设计文件的相对路径数组，可单独使用。姿势统一用片段的 `referenceView` 角度对，未设时沿用首份姿势设计的 `camera`。轨迹须换算为米，所填 `fps` 与片段一致。亚帧转整数时同步放大采样帧号、设计帧号和帧率。袖口、台沿等额外点放在原始 `p` 中，只参与计算。重建时用原始采样重测，页面可定位已有的问题帧，缺帧保留待核。
