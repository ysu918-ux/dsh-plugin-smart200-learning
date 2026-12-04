# 本地工具索引（129 个脚本，128 行）

`scripts/` 下 129 个脚本，128 行索引（`v2_unpack` / `v3_unpack` 同行）。第三列是判据、
边界与坑所在的那一页——**细节都在页里，这里只回答「有哪个工具、什么时候用它」**。

三页分工，别混：

| 想知道 | 看哪页 |
|---|---|
| 有哪个工具、什么时候用、判据在哪一页 | 本页 |
| 怎么跑、参数、退出码、依赖与边界（含每个回归的项数） | `references/tool-catalog.md` |
| 退出码两个族怎么分、参数打错为什么退 3 | `references/exit-contract.md` |

v5.139.0 之前这张表在 `SKILL.md` 正文里，占了近一万字符。搬出来的理由与路由表相同：
它是查找表，不该每次会话都读一遍。现值跑 `python scripts/package_check.py --budget` 看。

| 工具 | 干什么 | 判据与细节 |
|---|---|---|
| `scan_projects.py` | 按主题分类找例子 | `references/project-index.md` |
| `version_check.py` | 版本能力查询；`diff` 报两代之间多了/少了什么 | `references/version-matrix.md`（查一代）、`references/v33-whats-new.md`（查两代之差） |
| `claims.py` | 事实源读取层（`claims.jsonl` 的唯一读入口，被 `version_check` 与 `g2_*` 引用，不单独当命令用） | `references/version-matrix.md` |
| `constraint_check.py` | 一套配置的跨类冲突核对（十类码，一张表进） | `references/constraint-check.md` |
| `gen_deliverables.py` | 三个交付物生成器（点表 → 符号表 CSV、BOM、系统块建议值） | `references/gen-deliverables.md` |
| `package_check.py` | 十一项合规自检 | `references/doc-xref.md` |
| `gate_run.py` | 一条命令跑完七道门禁、给一个总判决（不新增判据，只跑 + 翻译退出码） | `references/gate-run.md` |
| `build_zip.py` | 按固定顶层目录打包 + 归档自检（七条码） | `references/build-zip.md` |
| `doc_xref_check.py` | 包内账本自检 | `references/doc-xref.md` |
| `doc_number_check.py` | 文档里的数字与产物对账 | `references/doc-number.md` |
| `json_contract_check.py` | `--json` 最小契约：带 `check` 的工具输出能不能并成一张表 | `references/json-contract.md` |
| `g2_migrate_check.py` | G1 到 G2 工程迁移核对 | `references/g2-migrate.md` |
| `g2_hsc_port_check.py` | G1 到 G2 迁移里 HSC 的后果核对 | `references/g2-hsc-port.md` |
| `g2_pid_port_check.py` | G1 到 G2 迁移里 PID 的后果核对 | `references/g2-pid-port.md` |
| `g2_profinet_port_check.py` | G1 到 G2 迁移里 PROFINET 的后果核对 | `references/g2-profinet-port.md` |
| `pto_stop_hold_check.py` | PTO 轴的停止、再启动与断电保持位置核对 | `references/pto-stop-hold.md` |
| `v90_abs_check.py` | 读 V90 绝对值编码器数值的核对 | `references/v90-abs.md` |
| `override_check.py` | 超驰（Override）的核对 | `references/override.md` |
| `hsc_retain_check.py` | 高速计数器当前值跨断电保持的核对 | `references/hsc-retain.md` |
| `hsc_freq_check.py` | HSC 频率模式的核对 | `references/hsc-freq.md` |
| `v90_modbus_check.py` | V90 Modbus Library 接口核对 | `references/v90-modbus-lib.md` |
| `hsc_flow_check.py` | 用高速脉冲测瞬时流量的核对 | `references/hsc-flow.md` |
| `s7_200_migrate_check.py` | S7-200 到 SMART 的脉冲与运动控制移植核对 | `references/s7-200-motion-migrate.md` |
| `check_smart_mcp.py` | MCP 依赖闸 | `references/mcp-and-binary.md` |
| `smart_mcp_cli.py` | Smart200MCP 只读 CLI | `references/mcp-and-binary.md` |
| `io_table.py` | 离线导出点表 | `references/mcp-and-binary.md` |
| `quiet_engine.py` | 引擎静默与收尾 | `references/headless-cli.md` |
| `xref_audit.py` | 跨块体检 X1–X5 | `references/struct-check.md` |
| `v2_unpack.py` / `v3_unpack.py` | 离线只读解包 | `references/mcp-and-binary.md` |
| `symbol_audit.py` | 符号表离线体检 S1–S6 | `references/symbol-table.md` |
| `project_inventory.py` | 整库离线盘点 | `references/project-index.md` |
| `project_diff.py` | 两工程离线对比 | `references/project-index.md` |
| `build_index.py` | 刷新 `references/project-index.md` 的生成区块 | `references/project-index.md` |
| `sys_symbols.py` | SM 区离线速查/比对/合并 | `references/system-symbols.md` |
| `deploy_awl.py` | AWL → 工程，引擎日志 + 独立 VALIDATE + 离线读回三方交叉 | `references/tool-catalog.md` |
| `symbol_import.py` | CSV 点表 → 符号表 | `references/symbol-table.md` |
| `smart200ctl.py` | `lint` 真纯 CLI | `references/headless-cli.md` |
| `sweep_projects.py` | 批量只读扫描导 AWL 后跑 lint，`--audit` 才做跨块体检 | `references/project-index.md` |
| `trace_analyze.py` | Trace CSV 离线分析 | `references/trace-analysis.md` |
| `trace_cfg_check.py` | G2 Trace 组态核算 | `references/trace-cfg.md` |
| `g2_motion_res_check.py` | G2 V3.2 运动控制资源预算 | `references/g2-motion-res.md` |
| `g2_io_capacity_check.py` | G2 ST32 扩展点数与槽位核算 | `references/g2-io-capacity.md` |
| `g2_motion_combo_check.py` | G2 运动控制组态合法性核对 | `references/g2-motion-combo.md` |
| `g2_scan_stat_check.py` | G2 多任务扫描时间核对 | `references/g2-scan-stat.md` |
| `memcard_check.py` | 存储卡核对 | `references/memcard.md` |
| `security_check.py` | 系统块「安全」核对 | `references/security.md` |
| `pointer_check.py` | 间接寻址（指针）核对 | `references/pointer-addressing.md` |
| `diag_reg_check.py` | 诊断寄存器三层判读 | `references/diag-reg.md` |
| `online_diag.py` | 在线层分层判据 | `references/online-troubleshooting.md` |
| `plc_read.py` | 只读客户端 | `references/online-troubleshooting.md` |
| `pto_check.py` | PTO/PWM 脉冲输出组态核对 | `references/pto-check.md` |
| `timer_check.py` | 定时器/计数器资源与分辨率核对 | `references/timer-check.md` |
| `int_check.py` | 中断事件号总账与中断程序核对 | `references/int-check.md` |
| `struct_check.py` | 程序结构静态核对 | `references/struct-check.md` |
| `motion_check.py` | 运动控制（向导轴）组态核对 | `references/motion-check.md` |
| `scan_check.py` | 扫描周期与看门狗预算 | `references/scan-check.md` |
| `freeport_check.py` | 自由口通信组态核对 | `references/freeport-check.md` |
| `dio_cfg_check.py` | 数字量 I/O 组态核对 | `references/dio-cfg.md` |
| `profinet_idev_check.py` | PROFINET 智能设备（I-device）传输区核对 | `references/profinet-idev.md` |
| `modbus_master_check.py` | Modbus RTU 主站轮询时序与资源核对 | `references/modbus-master.md` |
| `power_budget.py` | 扩展能力与电源预算核对 | `references/power-budget.md` |
| `vspace_check.py` | V 区占用总账与保持区规则核对 | `references/vspace-check.md` |
| `aq_check.py` | 模拟量输出换算与量程核对 | `references/aq-check.md` |
| `io_conflict_check.py` | I/O 点占用总账与跨功能冲突核对 | `references/io-conflict.md` |
| `hw_diag_check.py` | 硬件诊断模块报警字与 ID 字节解码 | `references/hw-diag.md` |
| `ouc_check.py` | 开放式用户通信（OUC）指令参数核对 | `references/ouc-check.md` |
| `putget_check.py` | S7 通信 GET/PUT 的 TABLE 参数核对 | `references/putget.md` |
| `modbus_tcp_check.py` | Modbus TCP 客户端/服务器参数核对 | `references/modbus-tcp.md` |
| `epos_check.py` | EPOS 指令库（SINA_POS）的参数核对 | `references/epos.md` |
| `uss_check.py` | USS 指令库调用表核对 | `references/uss.md` |
| `subr_check.py` | 子程序调用语义与局部变量核对 | `references/subroutine.md` |
| `string_check.py` | 字符串指令核对 | `references/string-instructions.md` |
| `table_check.py` | 表格指令核对 | `references/table-instructions.md` |
| `dio_wire_check.py` | 数字量 I/O 接线核对 | `references/dio-wiring.md` |
| `web_check.py` | Web 服务器组态与状态核对 | `references/web-server.md` |
| `store_check.py` | 存储区范围核对 | `references/store-range.md` |
| `resp_check.py` | 数字量响应时间预算与输出抑制回路核对 | `references/response-time.md` |
| `g2_group_blend_check.py` | G2 轴组过渡模式组合核对 | `references/g2-group-blend.md` |
| `clear_check.py` | 清除 PLC 存储区的影响核对 | `references/clear-plc.md` |
| `g2_fb_instance_check.py` | G2 功能块实例存储核对 | `references/g2-fb-instance.md` |
| `g2_arc_geom_check.py` | 圆弧插补几何参数核对 | `references/g2-arc-geom.md` |
| `g2_sync_check.py` | 齿轮与凸轮同步的建立条件核对 | `references/g2-sync-gear-cam.md` |
| `g2_torque_check.py` | 扭矩三条指令的分工与参数核对 | `references/g2-torque.md` |
| `g2_probe_check.py` | 探针（TouchProbe）的建立条件核对 | `references/g2-probe.md` |
| `g2_home_check.py` | 回零（MC_Home）的建立条件核对 | `references/g2-home.md` |
| `g2_aux_axis_check.py` | 辅助轴（Array[3]）的建立条件核对 | `references/g2-aux-axis.md` |
| `g2_restart_check.py` | 指令重启（Instruction Restart）的建立条件核对 | `references/g2-restart.md` |
| `g2_res_diag_check.py` | 运动控制资源不足的诊断路径核对 | `references/g2-res-diag.md` |
| `g2_task_mech_check.py` | 运动控制任务机制与超时门槛核对 | `references/g2-task-mech.md` |
| `g2_actual_infer_check.py` | IRT 轴实际值推断核对 | `references/g2-actual-infer.md` |
| `g2_stop_check.py` | 停止与暂停指令语义核对 | `references/g2-stop.md` |
| `g2_power_check.py` | 轴使能与 MC_Power 使用要求核对 | `references/g2-power.md` |
| `g2_group_enable_check.py` | 轴组使能与组态核对 | `references/g2-group-enable.md` |
| `g2_move_cmd_check.py` | 单轴定位与点动的参数与前提核对 | `references/g2-move-cmd.md` |
| `g2_reset_check.py` | 单轴错误复位（MC_Reset）的用法与期待核对 | `references/g2-reset.md` |
| `startup_check.py` | 上电后不运行：启动模式与两个硬件允许条件的核对 | `references/startup-mode.md` |
| `pid_autotune_check.py` | PID 自整定：能不能启动、结果算不算数的核对 | `references/pid-autotune.md` |
| `seek_cpu_check.py` | 下载时搜索不到 CPU：以太网六道闸门与 RS485 四个前提的核对 | `references/cannot-seek-cpu.md` |
| `download_init_check.py` | V3.0 下载项目初始化：下载之后哪些值留得住的核对 | `references/download-init.md` |
| `user_lib_check.py` | 用户自定义指令库：.smartlib 建不出来、看不见、调不动的核对 | `references/user-lib.md` |
| `udt_array_check.py` | UDT 与数组：V3.0 才有的两个数据类型与四条硬上限的核对 | `references/udt-array.md` |
| `db2_region_check.py` | DB2 区：1 MB 怎么分、谁能访问、强制上限 128 的核对 | `references/db2-region.md` |
| `download_upload_check.py` | 下载与上传：三个块分开勾、系统块不下不生效、编译过了下载也可能报错的核对 | `references/download-upload.md` |
| `install_env_check.py` | 装机这一层：装不进去、界面全是问号、卸载卸不干净的核对 | `references/install-env.md` |
| `data_block_check.py` | 数据块（给 V 区填初值的那张表）的写法与地址推进核对 | `references/data-block.md` |
| `symbol_table_check.py` | 符号表：一个名字只能给一个地址用，23 与 79 是硬上限 | `references/symbol-table.md` |
| `ip_addr_check.py` | 用程序读写 IP：GIP_ADDR 与 SIP_ADDR 的版本门槛与三项前提 | `references/ip-addr.md` |
| `for_next_check.py` | FOR-NEXT 循环：跑几次、嵌套几层、这一圈吃掉多少扫描时间 | `references/for-next.md` |
| `firmware_update_check.py` | 软件更新固件：哪种 CPU 能走、有什么前提、要多久 | `references/firmware-update.md` |
| `pou_encrypt_check.py` | 工程文件与块的加密：三层保护对象、两种密码长度、三道版本墙 | `references/pou-encrypt.md` |
| `round_pow_check.py` | 取整与幂运算：ROUND / TRUNC / EXP / LN 怎么写、算出来对不对 | `references/round-pow.md` |
| `bit_count_check.py` | 位计数：统计一个字节、字或双字里 1 的个数 | `references/bit-count.md` |
| `pwm_check.py` | 脉宽调制 PWM：周期、脉宽、占空比与三个输出点 | `references/pwm.md` |
| `exit_contract_check.py` | 退出码口径审计：全包 129 个脚本到底按不按 0/1/2/3 退 | `references/exit-contract.md` |
| `help_check.py` | 参数的帮助文本：`--help` 是用户唯一能看的东西 | `references/help-text.md` |
| `acq_reconcile.py` | 同一信号的采集侧对账（Trace/触摸屏/数据日志/报警四条路径） | `references/acq-reconcile.md` |
| `alarm_check.py` | 报警检查 | `references/alarm-check.md` |
| `analog_cfg_check.py` | 模拟量输入通道组态核对 | `references/analog-cfg.md` |
| `clock_check.py` | 时间戳链路核对 | `references/clock-check.md` |
| `conn_budget.py` | 以太网连接资源预算（分池计数） | `references/conn-budget.md` |
| `datalog_check.py` | 数据日志配置核对 | `references/datalog-check.md` |
| `hmi_tag_check.py` | HMI 变量表核对 | `references/hmi-tag-check.md` |
| `hsc_check.py` | 高速计数器组态核对 | `references/hsc-check.md` |
| `io_map.py` | I/O 分配与使用点比对 | `references/io-map.md` |
| `lint.py` | STL/AWL 文本 lint（非官方编译） | `references/headless-cli.md` |
| `modbus_map.py` | Modbus 点表 ↔ PLC 地址映射核对 | `references/modbus-mapping.md` |
| `pid_check.py` | PID 回路组态体检 | `references/pid-check.md` |
| `profinet_map.py` | PROFINET 站身份核对（设备名六条规则） | `references/profinet-topology.md` |
