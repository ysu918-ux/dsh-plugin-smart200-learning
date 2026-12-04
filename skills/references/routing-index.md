# 深入内容路由表（按需读，别一次全读）

**你要做的事 → 该读哪一页**。这是本包的「第二跳」：`SKILL.md` 只留处方与铁律，
按场景找页、找工具都在这里。

v5.139.0 之前这张表在 `SKILL.md` 正文里，占了近两万字符——每次会话都进上下文，
而一次对话通常只用到其中两三行。搬出来之后 `SKILL.md` 从三万多字符降到六千出头。

（这里不写精确字符数：搬走之前的那个版本已经不在包里，谁也没法拿今天的文件去核。
要核现值就跑 `python scripts/package_check.py --budget`，它现算现报。）

用法：按第一列的场景找一行，读第二列点到的页。**别一次全读**——这张表是索引，
不是教程；一行里的判据摘要只够判断「是不是这一页」，判断对不对得进页里看。

选工具（哪个脚本干什么、判据在哪页）见 `references/tool-index.md`；
工具的用法、参数、退出码见 `references/tool-catalog.md`。

| 你要做的事 | 读这个 |
| --- | --- |
| 先分类任务、证据优先级、证据标签、输入不完整处理 | `references/task-routing.md` |
| **查某台 CPU 支持什么功能 / 能不能用某个软件版本** | `references/version-matrix.md` + `scripts/version_check.py` |
| **Trace 导出的 CSV 怎么判** | `references/trace-analysis.md` + `scripts/trace_analyze.py` |
| **32768 点到底能记多久 / 我设了 20 点怎么只有 17 点 / 128 个轨迹是不是能同时采 128 个 / V3.2 上为什么找不到 1 ms 采样 / 存储卡轨迹下到任务 2 就报错** | `references/trace-cfg.md` + `scripts/trace_cfg_check.py` |
| **8 根 IRT + 5 根 PTO + 8 根虚拟到底行不行 / 启用了 HSC6 还能用几个编码器轴 / 4ms 周期最多几根 IRT 轴 / 凸轮关键点 361 还是 65535 / V3.1 上为什么没有 IRT 轴** | `references/g2-motion-res.md` + `scripts/g2_motion_res_check.py` |
| **扩到 272 点之后还能不能再加模块 / 128 AI 和 64 AI 是不是两个额度 / 我这份 V2 的模块清单能不能直接配 G2 / 插了 9 个模块为什么组态不上 / 272 DI 和 272 DO 能不能同时要** | `references/g2-io-capacity.md` + `scripts/g2_io_capacity_check.py` |
| **IRT 轴能不能进轴组 / 脉冲轴和 IRT 轴能不能一起做凸轮 / 伺服配在 RT 网络上为什么 MC_Power 报错 / IRT 轴用 3 号报文行不行 / 我这台能不能当别人的 IRT 从站 / 扭矩指令能用在脉冲轴上吗** | `references/g2-motion-combo.md` + `scripts/g2_motion_combo_check.py` |
| **扫描周期到底是多少 / SMW22 和 SMD528 该读哪个 / OB2 的超出周期次数 12 次说明什么 / 平均扫描时间为什么不在最小和最大之间 / Motion 的运行周期填 70000 为什么报错 / 存在位说没有却有数** | `references/g2-scan-stat.md` + `scripts/g2_scan_stat_check.py` |
| **存储卡插上去只有 STOP 灯闪，程序到底传进去没有 / V2 用 32 GB 的卡为什么没反应 / S7_JOB.S7S 里要写什么 / 固件更新完版本没变 / 恢复出厂能不能刷回旧固件 / 卡里同时有 SIMATIC.S7S 和 FWUPDATE.S7S 会不会刷错** | `references/memcard.md` + `scripts/memcard_check.py` |
| **系统块里选了 3 级是不是就锁上了 / 密码设了但软件不让下载 / 为什么改不回 1 级 / HMI 写 VW100 不报错却写不进去 / 4 级设完还能不能上传和在线监控 / 忘记密码能不能解 / 文本显示器为什么不用密码就能改模式** | `references/security.md` + `scripts/security_check.py` |
| **指针读出来的数是错的 / AC0 到底能不能当指针 / 数据表后面几个值开始乱 / 指针越界了为什么不报错 / 配方表用双字读行不行 / L 区能不能用指针 / MOVW 建指针为什么不对** | `references/pointer-addressing.md` + `scripts/pointer_check.py` |
| **SMW98 读到 7 是什么意思 / 扩展模块时好时坏但组态没错 / SM5.0 说没错误可别的读数有数 / SMW100 出来一个 16391 / 信号板 ID 到底读 SMB28 还是 SMB32 / SB 电池板 Alarm 灯亮读哪个字 / SM5.1 置 1 是不是模块坏了** | `references/diag-reg.md` + `scripts/diag_reg_check.py` |
| **PROFINET 站不可用怎么定位** | `references/profinet-topology.md` + `scripts/profinet_map.py` |
| **HMI 上数字乱码/跳变/显示成大数** | `references/hmi-tag-check.md` + `scripts/hmi_tag_check.py` |
| **Modbus 点表对不上** | `references/modbus-mapping.md` + `scripts/modbus_map.py` |
| **Modbus 主站一圈要多久 / 最后一台数据好几秒才变 / 从站断电后像卡死 / 加站加不上** | `references/modbus-master.md` + `scripts/modbus_master_check.py` |
| **扩展模块插满了带不动 / 个数没超却组态不上 / 5V 与 24V 到底够不够 / DT 换 DR 后 24V 就不够了 / CR20s 能不能加模块** | `references/power-budget.md` + `scripts/power_budget.py` |
| **V3.3 到底新增了什么 / 我这台能不能升 V3.3 / 升上去还能不能降回来 / 新出的模块和信号板有哪些 / ST32 升到 V3.3 存储区变没变** | `references/v33-whats-new.md` + `scripts/version_check.py` |
| **SR24 和 ST32 选哪个 / SR24 能不能做 PTO / 24 点的 G2 是不是更能扩 / SR24 的 1680 mA 能不能套到 ST32 上 / 继电器输出为什么不能做脉冲** | `references/g2-sr24.md` + `scripts/version_check.py` |
| **每样都够可凑一起跑不起来 / 这套配置有几处会当场翻车 / PTO 的点又当普通输出 / 端口又做主站又做从站 / 改了保持区却只下程序块 / 继电器拿来发脉冲 / 编码器轴和 HSC6 抢额度** | `references/constraint-check.md` + `scripts/constraint_check.py` |
| **点表要整理成能导的符号表 / 交一份采购清单 / 组态时照什么填 / 符号名重名了 / BOM 里的订货号是哪一代的** | `references/gen-deliverables.md` + `scripts/gen_deliverables.py` |
| **要交一个 zip / 解包后多了一层目录 / zip 里夹了 `__pycache__` / 交文件夹还是交压缩包 / 许可文件要不要一起发 / 顶层目录带版本号** | `references/build-zip.md` + `scripts/build_zip.py` |
| **V 区不够用 / 谁的段压了谁 / 断电后数丢了 / 保持区设不进去 / 数据块初值不生效 / 计数器断电后值在但触点不通** | `references/vspace-check.md` + `scripts/vspace_check.py` |
| **模拟量输出给定不对 / 变频器报断线 / 输出偏低 20% / 电流上不到 20 mA / 写 13824 量出来 5.02 V / 输出通道要不要 4~20 mA 档** | `references/aq-check.md` + `scripts/aq_check.py` |
| **报警不触发/一直闪/多条一起报** | `references/alarm-check.md` + `scripts/alarm_check.py` |
| **数据日志不对** | `references/datalog-check.md` + `scripts/datalog_check.py` |
| **同一个信号三处三个值** | `references/acq-reconcile.md` + `scripts/acq_reconcile.py` |
| **程序里写了某个 I/O 点，读回来永远是 0** | `references/io-map.md` + `scripts/io_map.py` |
| **第三个轴怎么都不动 / 电机走走停停脉冲发不完 / HSC1 计数一直是 0 / 编码器接 I0.0 限位也想接 I0.0 / 脉冲点和普通线圈撞了** | `references/io-conflict.md` + `scripts/io_conflict_check.py` |
| **改一个模拟量通道，隔壁那个跟着变了 / 超限了 PLC 不报警 / 热电阻断线读数还正常 / 通道组态里找不到用户电源报警 / 热敏电阻要不要选标定** | `references/analog-cfg.md` + `scripts/analog_cfg_check.py` |
| **高速计数器不计数/数少了/预置值到了不中断** | `references/hsc-check.md` + `scripts/hsc_check.py` |
| **频率模式选了读出来一直是 0 / 10 ms 窗口测 50 Hz 数值跳得没法看 / HSC1 想用模式 3 向导里根本没有 / 频率模式配了中断却不进** | `references/hsc-freq.md` + `scripts/hsc_freq_check.py` |
| **EM0_Err 读出来 16#0A 是什么意思 / 扩展模块报警字怎么拆 / 同一个模块的 ID 说没接而错误字节说报警 / 6 号槽的地址按公式算出来对不上** | `references/hw-diag.md` + `scripts/hw_diag_check.py` |
| **日志和报警的时间对不上 / 时间跳到 2000 年 / 屏上的时间跟 PLC 不一样** | `references/clock-check.md` + `scripts/clock_check.py` |
| **PID 不动作 / 一投自动就冲过头 / 参数自己会变** | `references/pid-check.md` + `scripts/pid_check.py` |
| **多个屏/上位机一起上就连不上 / 加一台设备就开始报错 / PUT 报 3 换了网线也没用** | `references/conn-budget.md` + `scripts/conn_budget.py` |
| **TCP_CONNECT 一直报错 / UDP 组态里找不到 RemPort / 通信库区压住了程序变量 / 收上来的数据总是少一截 / 一台能连一台连不上** | `references/ouc-check.md` + `scripts/ouc_check.py` |
| **PUT 报错误代码 1 不知道哪个参数错 / 指令上找不到 Done 位 / 只填了 5 个操作却说连接资源不够 / 同一个远程 CPU 写 3 条 PUT 是不是占 3 条连接 / 向导点了「建议」自动分配后数据就乱了 / V3.0 的 CPU 做被动端对方读不上来** | `references/putget.md` + `scripts/putget_check.py` |
| **MBUS_CLIENT 想写 8 个字只写进去 1 个 / RW 填 1、地址填 40001，发出去的却是 06 / Req 一直给 1 数据一动不动 / MaxIQ 设成 0 想省资源结果数字量全废 / 客户端和服务器同时做库区串了 / 向导点了「建议」跑起来就乱** | `references/modbus-tcp.md` + `scripts/modbus_tcp_check.py` |
| **SINA_POS 轴一动不动 Error 也不报 / 第一次上电不走第二次就好 / 跑程序段填了位置却跑到别的段 / 改个速度非要重新触发 Execute / 限位想接到 PLC 上 / 库存储区要留多少 / V90 PN 该选哪个报文** | `references/epos.md` + `scripts/epos_check.py` |
| **变频器 USS 通信报 8# 只有第一条参数读得回来 / 站号 3 到底该填 16#8 还是 16#3 / USS 库要留多少 V 区 / 读出来的频率一直跳变 / 两个口能不能都跑 USS / 汇川变频器能不能用 USS / V90 能不能用 USS 控** | `references/uss.md` + `scripts/uss_check.py` |
| **字符串变量留够没留够 / 复制过去后面几个字节乱了 / STR_LEN 返回值比字数大 / 常量串编译报超长 / 拼接之后溢出 / 查找返回 0 / 转换出来少了一截 / 中文字符串切出来是乱码** | `references/string-instructions.md` + `scripts/string_check.py` |
| **表格填满了还在填 / 空表里读出来是旧值 / 查表总是找不到 / 索引从 0 还是 1 开始 / FILL 之后表就废了 / 表格指令要不要加沿 / 表格最多放几条 / FND 的 CMD 填几** | `references/table-instructions.md` + `scripts/table_check.py` |
| **M40.0 为什么编不过 / LB100 在 V2 上到底有没有 / DB2 区是干什么的 / AIW112 还有没有通道 / VD24574 为什么写到区外去了 / HC0 能不能按字读** | `references/store-range.md` + `scripts/store_check.py` |
| **手机打开 PLC 的网页是白屏 / 向导里找不到 Web 服务器 / 网页能打开但只有「简介」和「起始」两页 / 监控表里配了 I0.0 为什么改不了 / 定时器的位为什么写不进去 / 注释写了三百字页面上只剩一半 / 网页最多能配几个用户几张表** | `references/web-server.md` + `scripts/web_check.py` |
| **NPN 传感器接上去 PLC 不动作 / 1M 到底接 24V 还是 0V / 同一组能不能混着接 / 5V 编码器该接哪个点 / 晶体管输出能不能带 220V 交流 / 继电器一组挂了两种电压 / DO 接 NPN 设备行不行 / 模块 DIAG 红灯一直闪** | `references/dio-wiring.md` + `scripts/dio_wire_check.py` |
| **子程序里放了一条上升沿，同周期调了两次就误动作 / 子程序不激活了输出还亮着 / 两个子程序都用 T37 互相打断 / 输出时有时无、条件不成立时保持上次的值 / TEMP 变量读出莫名其妙的数 / 子程序参数超过 16 个 / L 区不够用** | `references/subroutine.md` + `scripts/subr_check.py` |
| **脉冲发了没反应 / 频率改了波形没变 / 走一半停了 / 等脉冲发完等不到** | `references/pto-check.md` + `scripts/pto_check.py` |
| **设了 2 秒实际 0.2 秒 / PT 填 1000 怎么是 100 秒 / 想定 1 小时怎么都不对 / 子程序调两次定时器乱了** | `references/timer-check.md` + `scripts/timer_check.py` |
| **我挂 34 号以为是 HSC4 外部复位 / 同一个事件挂两个程序只有一个在跑 / ATCH 写了中断从来不进 / 定时中断 0 想设 500 ms 设不进去 / CR40 上挂 35 号报错** | `references/int-check.md` + `scripts/int_check.py` |
| **轴不走一使能就报警 / 找原点找不到撞了限位才停 / 走相对定位来回越多差越多 / 向导里配了 3 个轴第三个怎么都动不了 / 绝对定位报错说没有零位置** | `references/motion-check.md` + `scripts/motion_check.py` |
| **隔几秒就停一次报看门狗超时 / 扫描时间一会儿 8 ms 一会儿 120 ms / 加了段循环就开始偶发停机 / 定时中断里活干多了主程序被挤 / 调大看门狗到底有没有用** | `references/scan-check.md` + `scripts/scan_check.py` |
| **子程序里加了 JMP 一下载就报错 / 套了九层子程序就停机 / FOR 里数几千个数隔几秒停一次 / 顺控段里写普通线圈别的步也跟着动 / 中断里调了五层子程序偶发跑飞** | `references/struct-check.md` + `scripts/struct_check.py` |
| **自由口收不到数据 / 收到的帧粘成一坨 / 明明发了却一直说发送忙 / SMB87 到底怎么配 / 收一半就断了 / 字符接收中断进不去** | `references/freeport-check.md` + `scripts/freeport_check.py` |
| **按钮按一下没反应 / 开了脉冲捕捉还是偶尔漏 / 换了个接近开关就数不到 / 一按停止气缸就掉下来 / 系统块滤波到底该设多少** | `references/dio-cfg.md` + `scripts/dio_cfg_check.py` |
| **把 SMART 配成智能设备给上位 PLC 用，读到的永远是 0 / IB1152 报寻址范围无效 / 传输区加了九条加不上 / 多台设备地址都从 IB1152 开始怎么区分 / 向导里「智能设备」那个钮是灰的** | `references/profinet-idev.md` + `scripts/profinet_idev_check.py` |
| **要求 5 ms 响应可现场要等三十几毫秒 / 换了晶体管还是慢 / 滤波已经调到最小了 / 扫描周期不能再短了 / 按钮按了 PLC 就是没看到 / 继电器带电磁阀触点老是烧 / 抑制电路到底要不要加、加在哪** | `references/response-time.md` + `scripts/resp_check.py` |
| **两段插补连不起来 / 第二条运动一来第一条就断了 / 拐角处停了才转向 / 填了 Aborting 就报错 / TMStartVelocity 到底能配什么 / 圆弧接直线能不能不停车 / 急停之后还想接着走 / 后面几段怎么都不执行 / TransitionParam 填 200 行不行** | `references/g2-group-blend.md` + `scripts/g2_group_blend_check.py` |
| **清完程序输出还在动 / 比例阀停在半开 / 清完 IP 没变以为没清干净 / 清完时间还是原来那个 / 清之前要不要先停 / 替换值设了半天被清没了 / 复位出厂跟清所有块有什么不一样** | `references/clear-plc.md` + `scripts/clear_check.py` |
| **上升沿每周期都通 / 计数永远到不了设定值 / 定时器永远不动作 / 沿指令在 FB 里放 TEMP 还是 STATIC / G2 新指令 V3.2 有没有 / CTUD 加一次减一次怎么不动 / IEC 定时器 PT 填 1000 是 1 秒还是 10 秒 / TONR 的 Q 断电为什么不断 / 一个 FB 被调用两次实例怎么办** | `references/g2-fb-instance.md` + `scripts/g2_fb_instance_check.py` |
| **圆走不圆 / 半径不对 / 走了大半圈 / 方向反了 / 圆心填了没报错 / 三点定不出一段弧 / 相对能走绝对不走 / 加速度填 0 却冲得最猛 / PathChoice 填几** | `references/g2-arc-geom.md` + `scripts/g2_arc_geom_check.py` |
| **齿轮同步跟不住 / 凸轮走偏了 / 偏移填了没反应 / 从轴编号要比主轴大吗 / 参考类型填 0 还是 1 / 报 1037 指令不支持速度模式 / 凸轮跑着自己退了 / 主轴回零从轴猛地冲出去 / PTO 从轴能做的凸轮比 IRT 少什么** | `references/g2-sync-gear-cam.md` + `scripts/g2_sync_check.py` |
| **扭矩限不住 / 我要限幅用 Range 还是 Limiting / 报文 750 与 105 到底哪个 / 填了 0.13 驱动里显示 0ECA 怎么对应 / 限幅一点反应都没有 / 进了扭矩模式顶不住挡块 / 上限填负数为什么不对 / 超范围怎么不报错 / 斜坡填 0 是什么意思** | `references/g2-torque.md` + `scripts/g2_torque_check.py` |
| **探针抓不到位置 / 抓到的还是上一次的位置 / 只停了一条探针却全停了 / 同轴开两个探针后一个不工作 / 报 0x000E 或 0x000F / 报 0x1025 / 报 0x2C01 或 0x2C02 或 0x2C04 / IRT 轴的探针要不要在轴组态里分配输入点 / V3.1 迁到 V3.2 后探针不触发了** | `references/g2-probe.md` + `scripts/g2_probe_check.py` |
| **上电后回零状态没了 / 绝对定位前提示未回零 / MC_Home 的 Mode 该填哪个 / 填了 Mode 2 没反应 / Mode 3 报不支持 / 回零完成但位置不对 / 模态轴上回零后位置跳了 / IRT 轴回零选哪种方式 / 回零跑一半停了还报错 / 逼近速度比回零速度大 / 原点偏移不起作用** | `references/g2-home.md` + `scripts/g2_home_check.py` |
| **轴组里的第四个元素填了没反应 / 辅助轴跟着跑但速度跳了一下 / 辅助轴过冲被位置环拉回 / following error 只在过渡那一下出现 / 只让辅助轴动它却冲出去 / 前一条 Done 后辅助轴被按停 / PTO 轴组填了 Array[3] 什么也没发生 / 轴组的 X Y Z 单位要不要一致 / 辅助轴能不能用度 / 同一根辅助轴能不能同时进两个轴组** | `references/g2-aux-axis.md` + `scripts/g2_aux_axis_check.py` |
| **Busy 期间又给了一次 Execute / 走到一半改目标位置不生效 / 改了 Distance 还是按原来那个点停 / 换了个速度没反应 / 停止指令能不能改减速时间 / 齿轮比能不能在线改 / 凸轮表能换吗 / 重启指令报不报错 / 新目标是接着当前点算还是从头算 / 改参数把前面那段吃掉了** | `references/g2-restart.md` + `scripts/g2_restart_check.py` |
| **跑着跑着轴全停了 / CPU 突然进 STOP / 运动控制资源不足 / MC_USER_TASK 运行超时 / 加占比之后过一阵又停 / 扫描速率看不出问题 / 日志里有「超时」和「资源不足」/ 两个资源占比该看哪个 / 同一个扫描周期里一堆 MC 指令一起触发** | `references/g2-res-diag.md` + `scripts/g2_res_diag_check.py` |
| **运动任务和主程序谁先跑 / 为什么主程序里的逻辑慢了 / 中断里做补偿行不行 / IPO 按什么顺序插补 / 超时的门槛到底是多少 / 连续超几次才算超时 / 一次扫描超了算不算 / 没配 IRT 该按哪个周期算 / MC_USER_TASK 的门槛要不要乘两次 / 加占比为什么能把门槛抬高** | `references/g2-task-mech.md` + `scripts/g2_task_mech_check.py` |
| **齿轮或凸轮同步该用设定值还是实际值 / 换成实际值以后跟随轴为什么会滞后会抖 / 位置过滤与速度过滤的 T1 和 T2 该先调哪个 / 滞后值与容差范围填多少 / 选了激活微分以后速度滤波为什么白填 / 外推时间怎么算、补偿量从哪来 / 飞锯定长剪切要不要开外推** | `references/g2-actual-infer.md` + `scripts/g2_actual_infer_check.py` |
| **按了停止轴就再也不动了 / 停了想接着走要怎么做 / 减速过程中能不能直接给新目标 / 按了暂停回零怎么还在跑 / 到底该用 MC_Stop 还是 MC_Halt / 扭矩模式下停止没反应 / Jerk 填了为什么还是梯形 / 停止后轴是不是 Disabled 了** | `references/g2-stop.md` + `scripts/g2_stop_check.py` |
| **轴不动了 / 使能不上 / MC_Power 报 16#2001 / CPU 重新上电后轴使能失败 / Enable 用 SM0.0 行不行 / 给个脉冲为什么又禁用了 / 一个轴能不能写两个 MC_Power / 出错之后 Status 怎么自己掉了 / 用 Enable=FALSE 停轴行不行** | `references/g2-power.md` + `scripts/g2_power_check.py` |
| **轴组建不起来 / MC_GroupEnable 报错 / 使能之后单轴指令下不去 / 一个轴能不能进两个轴组 / 轴组名有什么限制 / PTO 和 IRT 能不能配一个组 / 轴组在动的时候点禁用为什么报错还不停 / MC_GroupReset 能不能顺带清单轴错误** | `references/g2-group-enable.md` + `scripts/g2_group_enable_check.py` |
| **绝对定位按下去轴不动 / MC_MoveAbsolute 为什么不生效 / 速度能不能填负数 / Direction 填了跟没填一样 / 点动能不能接在别的指令后面 / 两个点动按钮一起按会怎样 / 脉冲轴用速度控制模式报什么错** | `references/g2-move-cmd.md` + `scripts/g2_move_cmd_check.py` |
| **复位完 Error 还亮着 / MC_Reset 复位了但没反应 / 复位完过一会儿又红了 / 复位完能不能直接跑运动 / 轴组里的轴该用哪条复位 / EN 和 Execute 怎么给** | `references/g2-reset.md` + `scripts/g2_reset_check.py` |
| 要一套已知答案的工程样本试离线工具 | `tests/fixtures/make_fixtures.py` |
| 铁律全文 / 每条为什么这么定、错在哪、怎么验 | `references/hard-rules.md` |
| 分场景的验收细则 | `references/acceptance-checklist.md` |
| 无硬件怎么练、教学仿真器、它们的兼容边界 | `references/simulators.md` |
| 零基础 / 规划六阶段学习路径 | `references/learning-path.md` |
| 找某个主题的例子 / 练习工程 | `references/project-index.md` + `scripts/scan_projects.py` |
| 库里的工程变了，索引数字过时了 | `scripts/build_index.py --update` |
| 官方手册、课程、指令库、GitHub 生态索引 | `references/official-resources.md` |
| 软件固件兼容、G1/G2 迁移、PROFINET、RTU 错误、定时器、PID 与日志/Trace | `references/official-techniques.md` |
| G2 运动预算/HSC 互斥、模拟量编码与诊断、中断初始化/队列/库冲突 | `references/official-advanced.md` |
| nodes7/Node-RED、Snap7 版本/并发、Modbus 点表及 DSH 工程候选边界 | `references/github-data-tools.md` |
| 外部资料核实过程、有限检索结论与修正、GitHub 生态盘点 | `references/evidence-ledger.md` |
| AI/MCP 工具接入治理、六关执行清单、证据状态标签与报告模板、镜像三级判定 | `references/ai-agent-governance.md` |
| STL 文本静态检查原型 | `references/static-check-prototype.md` |
| 无界面/纯 CLI 能不能做、smart200ctl 导出与校验、窗口闪现边界 | `references/headless-cli.md` |
| 工程级导出/校验 CLI 与只读探查入口 | `scripts/smart200ctl.py`、`scripts/smart_mcp_cli.py` |
| 把 Excel 点表批量灌进符号表 | `scripts/symbol_import.py` |
| 把写好的 AWL 变成真工程 | `scripts/deploy_awl.py` |
| 真实工程批量扫描、规则命中统计与证据复现 | `scripts/sweep_projects.py` |
| 一次摸清一库工程的结构状况 | `scripts/project_inventory.py` |
| 同一题目的两版工程差在哪 | `scripts/project_diff.py` |
| SM0.1 是什么 / 时钟位有哪些 / 某位我这版 CPU 有没有 | `references/system-symbols.md`+ `scripts/sys_symbols.py` |
| 某条规则为什么不报警、静态检查的能力边界 | `references/rule-limitations.md` |
| GitHub 工具盘点与下一轮优化方向 | `references/github-directions-2026-11-27.md` |
| 编号踩坑与版本化修正 | `references/pitfalls.md` |
| 读/改/生成 .smart 工程、MCP 工具选择、V2/V3 格式、五关验证、AWL 实操 | `references/mcp-and-binary.md` |
| PLC 连不上 / 搜得到连不上 / `WinError 10054` / snap7 连不上 / V3.0+ Put/Get | `references/online-troubleshooting.md` + `scripts/online_diag.py <IP>` |
| 连上了要读值：CPU 信息 / 按地址读 / 按点表批量读 | `scripts/plc_read.py` |
| 查双线圈 / 未调用块 / 引用了不存在的块 | `scripts/xref_audit.py` |
| 要一张能打印的 I/O 点表 | `scripts/io_table.py` |
| 不装软件离线看 V3 工程的符号表/块清单 | `scripts/v3_unpack.py` |
| G2 V3.2 新功能、IRT 轴限制、8 条新指令、项目打包/RUN 模式编辑 | `references/official-techniques.md` §11 + `references/official-resources.md` |
| 检查 description 会不会误触发/漏触发 | `evals/run_evals.py` + `evals/triggers.json` |
| 改完规则怎么跑回归防退化、golden 用例在哪 | `tests/run_golden.py` |
| 工具命令、退出码与纯 CLI 边界速查 | `references/tool-catalog.md` |
| 表里填「是/否」还是「开/关」、填了「开」却说认不出、空着一列被当成「否」 | `references/bool-words.md` |
| 发布前合规自检 | `scripts/package_check.py` |
| **发版前想一条命令跑完七道门禁、只看一个总判决** | `references/gate-run.md` + `scripts/gate_run.py` |
| 包内交叉引用与自检覆盖 | `references/doc-xref.md` + `scripts/doc_xref_check.py` |
| **文档写的「这个测试 213 项」「demo 出四十三行样本」跟产物对不上** | `references/doc-number.md` + `scripts/doc_number_check.py` |
| **带 `check` 的工具 `--json` 各长各的，写个看板要按工具名分支** | `references/json-contract.md` + `scripts/json_contract_check.py` |
| **`--help` 里参数后面只有个 `--v-size V_SIZE`，没说填字节还是 KB** | `references/help-text.md` + `scripts/help_check.py` |
| G1 到 G2 工程怎么迁、会丢什么 | `references/g2-migrate.md` + `scripts/g2_migrate_check.py` |
| 迁移后高速计数器会变成什么样 | `references/g2-hsc-port.md` + `scripts/g2_hsc_port_check.py` |
| 迁移后 PID 回路还在不在、改向导要补什么 | `references/g2-pid-port.md` + `scripts/g2_pid_port_check.py` |
| 迁移后旧 PROFINET 向导还能不能用、设备要不要重加、台数够不够 | `references/g2-profinet-port.md` + `scripts/g2_profinet_port_check.py` |
| PTO 轴急停停不住、停完起不来、断电位置归零 | `references/pto-stop-hold.md` + `scripts/pto_stop_hold_check.py` |
| 读 V90 绝对值编码器读回来是 0 或差一大截 | `references/v90-abs.md` + `scripts/v90_abs_check.py` |
| 发新指令轴非要先停下、超驰到底支不支持 | `references/override.md` + `scripts/override_check.py` |
| HSC 断电后计数归零、系统块里设了保持也不管用 | `references/hsc-retain.md` + `scripts/hsc_retain_check.py` |
| V90 用 Modbus 子程序库控速度/位置，轴不动或 Done 不来 | `references/v90-modbus-lib.md` + `scripts/v90_modbus_check.py` |
| 流量计的脉冲要变成瞬时流量、流量偏小或差 1000 倍 | `references/hsc-flow.md` + `scripts/hsc_flow_check.py` |
| S7-200 的 PLS/PWM/EM253/MAP 程序搬到 SMART 上不动、走反或速度差几百倍 | `references/s7-200-motion-migrate.md` + `scripts/s7_200_migrate_check.py` |
| 下载完程序上电不跑、上电就停在 STOP、换了模块就起不来 | `references/startup-mode.md` + `scripts/startup_check.py` |
| PID 自整定点了一下没反应、整定完还不如手调、档位怎么选 | `references/pid-autotune.md` + `scripts/pid_autotune_check.py` |
| 下载时搜不到 CPU、昨天还能下今天不行、端口无法打开、CPU 不支持该功能 | `references/cannot-seek-cpu.md` + `scripts/seek_cpu_check.py` |
| V3.0 下载完参数全变 0、勾了保持上次运行的值还是清零、重新初始化会不会清保持区 | `references/download-init.md` + `scripts/download_init_check.py` |
| 自己做的库建不出来、建完指令树里看不见、改了个版本原库不见了 | `references/user-lib.md` + `scripts/user_lib_check.py` |
| V2.x 里找不到 UDT 这一项、数组按 1 起数总差一个、UDT 加了字段之后 DB 地址全串了 | `references/udt-array.md` + `scripts/udt_array_check.py` |
| 程序里写 DB2W0 编译报错、HMI 按 DB2 地址填读不到、就强制了十几个变量怎么说超了 | `references/db2-region.md` + `scripts/db2_region_check.py` |
| 离线编译没红叉、一点下载就报编译错误 / IP 改了下载完还是原来的 / 上传上来只剩一个主程序 | `references/download-upload.md` + `scripts/download_upload_check.py` |
| 软件装到一半报 DLL 函数调用失败、卸载重装还是同一个错 / 软件打开了但菜单全是问号 / 这台 Win10 是 32 位的到底能不能装 | `references/install-env.md` + `scripts/install_env_check.py` |
| 数据块里一按回车就报地址非法 / 隐式赋值不知道落在哪个地址 / 以为 SMART 能像 S7-300 那样新建一个 DB 块 | `references/data-block.md` + `scripts/data_block_check.py` |
| 符号名打到第 24 个字符就输不进去 / 两张符号表里各写了一次同一个名字 / 改完名程序里还是旧名还带波浪线 | `references/symbol-table.md` + `scripts/symbol_table_check.py` |
| 程序里写了 SIP_ADDR 但 IP 还是原来的 / 指令树里根本找不到 GIP_ADDR / 改完 IP 软件立刻掉线以为改坏了 | `references/ip-addr.md` + `scripts/ip_addr_check.py` |
| FOR 循环少算一次/ 嵌套写了九层编译不过 / 加了循环扫描周期变长甚至 CPU 停机红灯 | `references/for-next.md` + `scripts/for_next_check.py` |
| 固件更新按钮是灰的 / 升完版本还是旧的 / RS485 升了一个多小时以为卡住 / 更新中断电了以为 CPU 变砖 | `references/firmware-update.md` + `scripts/firmware_update_check.py` |
| 同一把密码系统块能设、块属性里不让设 / V2.8 加密的项目到车间打不开 / 调个带锁的块报错就以为加密了不能用 | `references/pou-encrypt.md` + `scripts/pou_encrypt_check.py` |
| 16.5 取整变成 16 / 10 的 n 次方不会写、找不到 POW / lg 按 LN 算差了 2.3 倍 / 开三次方以为要写循环 | `references/round-pow.md` + `scripts/round_pow_check.py` |
| 8 台设备跑了几台数不对 / 循环次数填了 16 却统计字节 / 判断移出位用了 SM0.0 / 台数一直涨 | `references/bit-count.md` + `scripts/bit_count_check.py` |
| PWM 周期想设 1ms 设不了 / 占空比 100% 怎么不发了 / 脉宽填 2μs 波形不对 / 运行中改时基没反应还多了个错 | `references/pwm.md` + `scripts/pwm_check.py` |
| 参数打错了却报「判不了」/ 传了个目录就退 1 说查出问题 / 退出码 4 是什么意思 / 工具崩了怎么分清是我的数据还是它的 bug / 同一个工具里 2 有两个意思 | `references/exit-contract.md` + `scripts/exit_contract_check.py` |
| 版本变更与设计决定 | `CHANGELOG.md` |
