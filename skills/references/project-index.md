# 本地项目库索引

根目录：`D:/PLC/smart200/`。**V2 `.smart` 147 个 + V3 `.smartV3` 2 个 = 149 个工程**，
另有 1 个指令库 `.smartlib`、9 份笔记（docx/pdf）、165 张截图。

`.smart` 是二进制容器（V2 文件头 `SH3\x00` + 版本串 `R02.04.00.00` + 0x70 处 zlib 流；
V3 是 `R03.xx` + AES-256-GCM 外壳），**不能用文本工具读写**。但本包能**离线读出**它的
结构：符号表、块清单、CPU 型号与固件、块体尺寸（`scripts/v2_unpack.py` / `v3_unpack.py` /
`project_inventory.py`）。**读不到的是梯级逻辑**——逐网络指令仍须引擎导出 AWL 或由用户截图。

> 本页两个带 `GEN` 标记的区块由 `scripts/build_index.py` 自动生成，**不要手改**；
> 库里的工程有增减时，跑一次 `python scripts/build_index.py --root D:/PLC/smart200 --update references/project-index.md`
> 刷新即可，`--check` 只校验是否过期（过期退出码 1）。

> 本页涉及的工具：
>
> - `python scripts/project_diff.py A.smart B.smart`
> - `python scripts/sweep_projects.py --root D:/PLC --limit 25 --json 报告.json`
>
> 参数、退出码与样本表头见 `references/tool-catalog.md`。

## 目录职责

- `smart200项目/`：主练习库，按题目命名（139 个工程）。
- `笔记/`：PDF/DOCX 手册与向导说明，另有"灌装机资料/""深圳分拣机入库资料.zip"等工程附件。
- `图片/`：165 张软件截图与微信沟通截图，多为程序界面、参数配置、报文与接线。
- `备份_20261013/`：通信类工程的早期备份（Modbus RTU/TCP 主站从站各2份）。
- 根目录 `S7 200 SMART G2 运动控制.smartV3`、`项目 1.smartV3`：V3 版本工程；`G2的运动控制.png` 是 V3 轴配置面板截图。

## 按主题的项目分组（练习库速查）

**开关量与顺序**
点动+连动 / 点动+ 连动 2、自锁+互锁、自锁互锁-复现、定时器、定时器训练1-3、闪烁5次、2s循环闪烁1-3、顺启逆停、7个灯顺启逆停、7个灯、7个灯2、先入信号优先回路1-3、红绿灯、彩灯控制系统1-2、喷泉、喷泉 比较指令、星三角启动、小车往返控制、顺序控制、图形切换1-2/我的/空白版、咪鼠写的

**数据运算与位操作**
四则运算、取反指令、wand指令、WOR指令指令、WXOR指令、SHRB指令、SHRB指令应用至混合液体装置、SHRB指令自动搅拌机、表格、表格 录入32位表格、表格存放物体、表格应用 烧瓷器、自动售货机 mov指令fill指令、自动售货机 比较指令、超市购物折扣、转化、弧度值、抛物线上任意点的值、封装的三角函数、画个方块、时钟、记录设备运行时间、scale.smartlib

**定时器/计数器综合**
污水处理厂 定时器计数器比较指令、灌装机、灌装机完整版、实践项目1（完成版/底座/底座调试板/底座貌似完成版/递增比较指令/调试板/貌似完成版）、实践项目2（含调试板/貌似完成版）

**中断与编码器**
用中断编写简单程序、中断指令做小灯闪烁（比较版/计时器板）、使用编码器控制运料系统（含中断版）、运料系统--高速计数版（3版）、9号编码器控制运动、高速中断控制小车、高速计数器手动设置、高速计数器控制 推杆（教版/普通）、高速计数器练习3-4、高速计数器设置 中断程序激活/来回激活3个灯（各2版）

**高速脉冲与运动控制**
高速脉冲实验1-2、高速脉冲练习1-2、速度控制模式、转矩控制模式、Z轴电动控制、运动控制步进电机运料程序、运动控制设置、三菱、三菱插补、三菱插补2、三角形

**通信（主/从成对）**
modbus rtu 主站/主站2、modbus rtu 从站/从站2、MODBUS RTU 变频器通信连接、modbustcp 主站/主站1、modbustcp 从站/从站1、profinet主站/主站2、profinet从站/从站2、profinet跑马灯主站2/从站2、PRO练习主1--跑马灯老师的程序/PRO练习从2--跑马灯 老师的程序、GET PUT主1、GET PUT从2、GETPUT2台控制1台IB0-QB0、GETPUT一台控制2台IB0-QB0、TCP 主站/TCP 主站跑马灯、TCP从站/TCP从站跑马灯、主站、从站、变频器 过山车 主站/从站、变频器，2S切换一个模式

**模拟量与变频**
模拟量1、模拟量2、变频器编写.png、实际运行频率.png、RV21系列变频器使用手册 V1.0（RN版）.pdf、RV21…高速脉冲20270706(1).pdf

**过程控制与机电一体化**
洗衣机、自动搅拌机1-2、自动引流售货机系统1-3、自动售货机系列、实时采集转录.smart

## 库的构成（自动生成）

<!-- GEN:stats -->
根目录：`D:/PLC/smart200`

| 项 | 数量 |
|---|---|
| V2 `.smart` 工程 | **147** |
| V3 `.smartV3` 工程 | **2** |
| 工程合计 | **149** |
| 指令库 `.smartlib` | 1 |
| 笔记（docx/pdf/xlsx/md） | 9 |
| 截图（png/jpg） | 165 |

CPU 型号分布（取自工程里配的型号，**不是从 PLC 读回的**）：`CPU ST30` ×96、`CPU ST20` ×46、`CPU ST40` ×4、`CPU ST60` ×2、`CPU ST32` ×1

工程分布目录：`smart200项目` 139 个、`备份_20261013` 8 个、`.` 2 个
<!-- /GEN:stats -->

## 检索用法

用户问"有没有 XX 的例子"时：
1. 先用文件名关键词在该索引中匹配主题组。
2. 命中后给出完整路径 `D:/PLC/smart200/smart200项目/<文件名>.smart` 和一句用途说明。
3. 明确提醒：要逐梯级分析需用户打开工程截图，AI 无法直接解析 `.smart` 二进制内容。
4. 若本地无对应示例，再从 `references/official-resources.md` 的官方例程或 GitHub 库中找替代。

## 全量清单（自动生成，按六阶段分组）

阶段归属是**按主题关键词做的学习顺序建议**，不是官方课程分级；同一阶段内按块数、
用户变量数升序，简单的排在前面，便于"从能跑通的开始"。
主题关键词与 `scripts/scan_projects.py` 共用一套；文件名判不出来时用**块名兜底**
（`MC_*`、`MBUS_*`、`X轴` 这类块名有信息量）。

<!-- GEN:list -->
### 阶段1 开关量逻辑（50 个）

| 工程 | 格式 | CPU | 块 | 用户变量 | 目录 |
|---|---|---|---|---|---|
| 2s循环闪烁.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 2s循环闪烁2.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 2s循环闪烁3.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 3种循环控制灯.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 7个灯.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 定时器.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 定时器训练1.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 定时器训练2.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 点动+连动.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 自锁+互锁.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 自锁互锁-复现.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 顺启逆停.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 7个灯2.smart | V2 | CPU ST20 | 3 | 2 | smart200项目 |
| 闪烁5次.smart | V2 | CPU ST20 | 3 | 2 | smart200项目 |
| 喷泉  比较指令.smart | V2 | CPU ST20 | 3 | 3 | smart200项目 |
| 7个灯顺启逆停.smart | V2 | CPU ST20 | 3 | 5 | smart200项目 |
| 污水处理厂 定时器计数器比较指令.smart | V2 | CPU ST20 | 3 | 5 | smart200项目 |
| 点动+ 连动  2.smart | V2 | CPU ST20 | 3 | 5 | smart200项目 |
| 定时器训练3.smart | V2 | CPU ST20 | 3 | 7 | smart200项目 |
| 彩灯控制系统2.smart | V2 | CPU ST20 | 3 | 7 | smart200项目 |
| 星三角启动.smart | V2 | CPU ST30 | 3 | 7 | smart200项目 |
| 先入信号优先回路.smart | V2 | CPU ST20 | 3 | 9 | smart200项目 |
| 先入信号优先回路2.smart | V2 | CPU ST20 | 3 | 9 | smart200项目 |
| 先入信号优先回路3.smart | V2 | CPU ST20 | 3 | 9 | smart200项目 |
| 喷泉.smart | V2 | CPU ST20 | 3 | 10 | smart200项目 |
| 彩灯控制系统.smart | V2 | CPU ST20 | 3 | 12 | smart200项目 |
| 红绿灯.smart | V2 | CPU ST20 | 3 | 13 | smart200项目 |
| 顺序控制.smart | V2 | CPU ST30 | 3 | 14 | smart200项目 |
| 洗衣机.smart | V2 | CPU ST20 | 3 | 16 | smart200项目 |
| 自动搅拌机2.smart | V2 | CPU ST20 | 3 | 17 | smart200项目 |
| 自动引流售货机系统3.smart | V2 | CPU ST20 | 3 | 19 | smart200项目 |
| 自动搅拌机.smart | V2 | CPU ST20 | 3 | 19 | smart200项目 |
| 实践项目1调试板.smart | V2 | CPU ST20 | 3 | 21 | smart200项目 |
| 自动引流售货机系统.smart | V2 | CPU ST20 | 3 | 21 | smart200项目 |
| 自动引流售货机系统2.smart | V2 | CPU ST20 | 3 | 21 | smart200项目 |
| 灌装机.smart | V2 | CPU ST60 | 3 | 24 | smart200项目 |
| 自动售货机 比较指令.smart | V2 | CPU ST20 | 3 | 26 | smart200项目 |
| 实践项目1完成版.smart | V2 | CPU ST40 | 3 | 27 | smart200项目 |
| 自动售货机 mov指令fill指令.smart | V2 | CPU ST20 | 3 | 28 | smart200项目 |
| 实践项目2调试板.smart | V2 | CPU ST20 | 3 | 38 | smart200项目 |
| 实践项目1底座.smart | V2 | CPU ST40 | 3 | 47 | smart200项目 |
| 实践项目1底座调试板.smart | V2 | CPU ST20 | 3 | 47 | smart200项目 |
| 实践项目1底座貌似完成版  递增比较指令.smart | V2 | CPU ST20 | 3 | 47 | smart200项目 |
| 实践项目1底座貌似完成版.smart | V2 | CPU ST20 | 3 | 47 | smart200项目 |
| 实践项目2.smart | V2 | CPU ST40 | 3 | 48 | smart200项目 |
| 实践项目2貌似完成版.smart | V2 | CPU ST20 | 3 | 49 | smart200项目 |
| 程序块控制小车.smart | V2 | CPU ST30 | 7 | 25 | smart200项目 |
| 小车往返控制.smart | V2 | CPU ST30 | 8 | 17 | smart200项目 |
| 程序块控制小车 教版.smart | V2 | CPU ST30 | 8 | 29 | smart200项目 |
| 灌装机完整版.smart | V2 | CPU ST60 | 9 | 25 | smart200项目 |

### 阶段2 比较、运算与数据搬运（20 个）

| 工程 | 格式 | CPU | 块 | 用户变量 | 目录 |
|---|---|---|---|---|---|
| SHRB指令.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| WOR指令指令.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| WXOR指令.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| wand指令.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 取反指令.smart | V2 | CPU ST20 | 3 | 0 | smart200项目 |
| 表格  录入32位表格.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 封装的三角函数.smart | V2 | CPU ST30 | 3 | 4 | smart200项目 |
| 记录设备运行时间.smart | V2 | CPU ST30 | 3 | 4 | smart200项目 |
| 弧度值.smart | V2 | CPU ST20 | 3 | 6 | smart200项目 |
| 超市购物折扣.smart | V2 | CPU ST20 | 3 | 7 | smart200项目 |
| 四则运算.smart | V2 | CPU ST20 | 3 | 8 | smart200项目 |
| 抛物线上任意点的值.smart | V2 | CPU ST20 | 3 | 8 | smart200项目 |
| SHRB指令应用至混合液体装置.smart | V2 | CPU ST30 | 3 | 14 | smart200项目 |
| 表格.smart | V2 | CPU ST30 | 3 | 14 | smart200项目 |
| 时钟.smart | V2 | CPU ST30 | 3 | 15 | smart200项目 |
| SHRB指令自动搅拌机.smart | V2 | CPU ST30 | 3 | 17 | smart200项目 |
| 画个方块.smart | V2 | CPU ST30 | 3 | 20 | smart200项目 |
| 转化.smart | V2 | CPU ST20 | 3 | 23 | smart200项目 |
| 表格应用  烧瓷器.smart | V2 | CPU ST30 | 3 | 43 | smart200项目 |
| 表格存放物体.smart | V2 | CPU ST30 | 4 | 16 | smart200项目 |

### 阶段3 中断与高速计数（18 个）

| 工程 | 格式 | CPU | 块 | 用户变量 | 目录 |
|---|---|---|---|---|---|
| 高速计数器手动设置.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 中断指令做小灯闪烁  比较版.smart | V2 | CPU ST30 | 4 | 0 | smart200项目 |
| 中断指令做小灯闪烁  计时器板.smart | V2 | CPU ST30 | 4 | 0 | smart200项目 |
| 高速计数器练习4.smart | V2 | CPU ST30 | 4 | 11 | smart200项目 |
| 高速计数器练习3.smart | V2 | CPU ST30 | 5 | 0 | smart200项目 |
| 高速计数器设置  中断程序来回激活3个灯 2.smart | V2 | CPU ST30 | 5 | 0 | smart200项目 |
| 高速计数器设置  中断程序来回激活3个灯.smart | V2 | CPU ST30 | 5 | 0 | smart200项目 |
| 高速计数器设置  中断程序激活3个灯.smart | V2 | CPU ST30 | 5 | 0 | smart200项目 |
| 使用编码器控制运料系统   中断指令编写.smart | V2 | CPU ST30 | 5 | 11 | smart200项目 |
| 高速计数器控制 推杆.smart | V2 | CPU ST30 | 5 | 14 | smart200项目 |
| 使用编码器控制运料系统.smart | V2 | CPU ST30 | 5 | 16 | smart200项目 |
| 高速计数器控制 推杆  教版.smart | V2 | CPU ST30 | 5 | 17 | smart200项目 |
| 用中断编写简单程序.smart | V2 | CPU ST30 | 6 | 3 | smart200项目 |
| 高速中断控制小车.smart | V2 | CPU ST30 | 7 | 9 | smart200项目 |
| 运料系统--高速计数版.smart | V2 | CPU ST30 | 7 | 10 | smart200项目 |
| 9号编码器控制运动.smart | V2 | CPU ST30 | 7 | 11 | smart200项目 |
| 运料系统--高速计数版  循环版.smart | V2 | CPU ST30 | 7 | 11 | smart200项目 |
| 运料系统--高速计数版循环版.smart | V2 | CPU ST30 | 7 | 12 | smart200项目 |

### 阶段4 高速脉冲与运动控制（19 个）

| 工程 | 格式 | CPU | 块 | 用户变量 | 目录 |
|---|---|---|---|---|---|
| Z轴电动控制.smart | V2 | CPU ST30 | 3 | 3 | smart200项目 |
| 转矩控制模式.smart | V2 | CPU ST30 | 3 | 5 | smart200项目 |
| 速度控制模式.smart | V2 | CPU ST30 | 3 | 5 | smart200项目 |
| 运动控制设置.smart | V2 | CPU ST30 | 3 | 7 | smart200项目 |
| 高速脉冲实验.smart | V2 | CPU ST30 | 3 | 15 | smart200项目 |
| 高速脉冲实验2.smart | V2 | CPU ST30 | 3 | 15 | smart200项目 |
| 运动控制步进电机运料程序.smart | V2 | CPU ST30 | 3 | 16 | smart200项目 |
| 高速脉冲练习1.smart | V2 | CPU ST30 | 3 | 17 | smart200项目 |
| 高速脉冲练习2.smart | V2 | CPU ST30 | 3 | 20 | smart200项目 |
| 三菱.smart | V2 | CPU ST30 | 5 | 19 | smart200项目 |
| 三角形.smart | V2 | CPU ST30 | 5 | 19 | smart200项目 |
| 三菱插补.smart | V2 | CPU ST30 | 5 | 20 | smart200项目 |
| 三菱插补2.smart | V2 | CPU ST30 | 5 | 20 | smart200项目 |
| S7 200 SMART G2 运动控制.smartV3 | V3 | CPU ST32 | 8 | 37 | . |
| 图形切换.smart | V2 | CPU ST30 | 9 | 26 | smart200项目 |
| 图形切换2.smart | V2 | CPU ST30 | 9 | 26 | smart200项目 |
| 图形切换空白版.smart | V2 | CPU ST30 | 9 | 26 | smart200项目 |
| 项目 1.smartV3 | V3 | CPU ST40 | 9 | 73 | . |
| 图形切换。我的.smart | V2 | CPU ST30 | 10 | 29 | smart200项目 |

### 阶段5 通信（成对核对）（38 个）

| 工程 | 格式 | CPU | 块 | 用户变量 | 目录 |
|---|---|---|---|---|---|
| GETPUT2台控制1台IB0-QB0.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| GETPUT一台控制2台IB0-QB0.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| PRO练习主1--跑马灯老师的程序.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| PRO练习从2--跑马灯 老师的程序.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| TCP 主站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| TCP 主站跑马灯.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| TCP从站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| TCP从站跑马灯.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| modbus rtu 主站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| modbus rtu 主站.smart | V2 | CPU ST30 | 3 | 0 | 备份_20261013 |
| modbus rtu 主站2.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| modbus rtu 主站2.smart | V2 | CPU ST30 | 3 | 0 | 备份_20261013 |
| modbus rtu 从站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| modbus rtu 从站.smart | V2 | CPU ST30 | 3 | 0 | 备份_20261013 |
| modbus rtu 从站2.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| modbus rtu 从站2.smart | V2 | CPU ST30 | 3 | 0 | 备份_20261013 |
| modbustcp 主站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| modbustcp 主站.smart | V2 | CPU ST30 | 3 | 0 | 备份_20261013 |
| modbustcp 主站1.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| modbustcp 主站1.smart | V2 | CPU ST30 | 3 | 0 | 备份_20261013 |
| modbustcp 从站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| modbustcp 从站.smart | V2 | CPU ST30 | 3 | 0 | 备份_20261013 |
| modbustcp 从站1.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| modbustcp 从站1.smart | V2 | CPU ST30 | 3 | 0 | 备份_20261013 |
| profinet主站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| profinet主站2.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| profinet从站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| profinet从站2.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| profinet跑马灯主站2.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 主站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 从站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 变频器  过山车 从站.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 变频器，2S切换一个模式.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| GET PUT主1.smart | V2 | CPU ST30 | 3 | 1 | smart200项目 |
| GET PUT从2.smart | V2 | CPU ST30 | 3 | 1 | smart200项目 |
| 变频器  过山车 主站.smart | V2 | CPU ST30 | 3 | 1 | smart200项目 |
| profinet跑马灯从站2.smart | V2 | CPU ST30 | 3 | 2 | smart200项目 |
| MODBUS RTU 变频器通信连接.smart | V2 | CPU ST30 | 3 | 5 | smart200项目 |

### 阶段6 模拟量、PID 与综合（3 个）

| 工程 | 格式 | CPU | 块 | 用户变量 | 目录 |
|---|---|---|---|---|---|
| 模拟量1.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 模拟量2.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
| 实时采集转录.smart | V2 | CPU ST30 | 5 | 14 | smart200项目 |

### 未归类（先看文件名再定）（1 个）

| 工程 | 格式 | CPU | 块 | 用户变量 | 目录 |
|---|---|---|---|---|---|
| 咪鼠写的.smart | V2 | CPU ST30 | 3 | 0 | smart200项目 |
<!-- /GEN:list -->
