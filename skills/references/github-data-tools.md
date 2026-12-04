# GitHub新增资料：点表、只读采集与数据有效性

核实日期：2026-11-26。这里只登记已有资料未覆盖的通信项目和可迁移教学方法，不打包第三方源码、不安装依赖、不连接PLC。以下四项均未在本次所读README明确保证S7-200 SMART兼容：统一标为“通用S7/Modbus参考，SMART需按CPU/固件/协议组态验证”。它们不是.smart/.smartV3工程解析器，也不是SMART梯形图仿真器。

## 1. 候选与许可门禁

| 项目及一手来源 | 本次价值 | 许可核实 | SMART边界 |
|---|---|---|---|
| https://github.com/plcpeople/nodeS7 | Node.js标签翻译、批量读、通信质量 | nodeS7.js内MIT声明 | README主要列300/400/1200/1500；明确并非所有S7-200类型受支持 |
| https://github.com/st-one-io/node-red-contrib-s7 | Endpoint点表、周期、S7 In消息与diff | LICENSE：GPL-3.0-or-later | 通用S7节点；LOGO映射表不能直接当SMART点表 |
| https://github.com/pymodbus-dev/pymodbus | 读寄存器、异常响应、32位数据解码 | LICENSE正文BSD-3-Clause；API徽章Other不代表没有许可 | Modbus客户端不是SMART程序运行器 |
| https://github.com/epsilonrt/mbpoll | 一次只读轮询、PDU零基、类型和字序 | COPYING：GPLv3 | 需PLC/设备实际提供相应Modbus服务，不能凭以太网口判支持 |

许可正文：
- https://github.com/plcpeople/nodeS7/blob/master/nodeS7.js
- https://github.com/st-one-io/node-red-contrib-s7/blob/master/LICENSE
- https://github.com/pymodbus-dev/pymodbus/blob/dev/LICENSE
- https://github.com/epsilonrt/mbpoll/blob/master/COPYING

仓库名是nodeS7，npm包名是nodes7；Node-RED节点底层使用@st-one-io/nodes7，不默认与plcpeople旧回调API相同。PyModbus正式仓库是pymodbus-dev/pymodbus，不用空仓pyModbus/pymodbus作资料源。GPL项目可阅读教学，但修改/再分发软件仍需核对许可义务；“可公开下载”不等于任意再许可。

## 2. 先建立点表，不先写连接代码

对每个点记录：标签、业务含义、PLC区域/地址、类型及长度、协议地址、零/一基、字节序/字序、缩放和单位、有效范围、采样周期、读写权限、成功时间及质量。点表在文字中描述即可，不为资料整理额外生成Excel。

- S7地址和Modbus地址是不同层：DB1,REAL4等是某客户端库的地址字符串，40001等是功能区显示编号，PDU起始偏移又是另一层。
- SMART的V区与某S7客户端DB表示的对应关系必须由该客户端与目标PLC的证据确认；nodeS7 README中的LOGO DB1→VM说明不证明SMART映射。
- 六位464006表示法只限支持它的SMART库/设备规则，不是可发送的16位PDU地址。已有变频器16#FA05=64005案例要确认设备文档是地址还是一基编号，再确定偏移。
- 连续两字节/两寄存器的字节顺序、寄存器顺序分开写；先保留原始值，不靠“交换到看起来正常”为证据。
- 只读教程不得包含writeItems、S7 Out、写寄存器、强制、下载或启停。只读操作仍会产生网络负载；现场采集需用户确认目标与授权，有限速和超时。

## 3. nodeS7：把读值和质量一起交付

一手README给出的可迁移流程：

1. 经确认的地址点表交给setTranslationCB。
2. addItems登记需要的标签，并登记_COMMERR通信状态。
3. readAllItems回调检查anythingBad，再处理values。
4. 出错时保留诊断，但不把缓存旧值标成新鲜成功数据。

API形态（只作阅读提示，未组态IP/地址，不是可直接运行的SMART例程）：

```javascript
conn.setTranslationCB(function(tag) { return variables[tag]; });
conn.addItems(tags);
conn.addItems('_COMMERR');
conn.readAllItems(function(anythingBad, values) {
    // 检查通信质量；另行记录最后成功时间与过期状态。
});
```

anythingBad表示存在坏质量项，不等于每个标签都坏；须结合对应返回值和具体库行为处理。自动重连不代表断线期间数值仍有效。不要复制README完整例程中实际执行的writeItems；本包不提供它的写调用。不要把Snap7模式3猜成nodeS7也有的接口。

练习：在无需真机的纸面点表中分别设计正常、断线、超时、重连四种结果，要求输出value、quality、last_success、stale。连接成功只是协议层结果，不代表读对地址或设备逻辑正确。

## 4. Node-RED：消息模式与diff的边界

Endpoint设置目标IP、变量表和cycle time；S7 In支持：单变量、全变量逐条消息、全变量对象。选择方式按消费端需要，不选“最多消息”当最完整。

- 每个变量每周期发消息会放大消息数量；评估变量数、周期和下游处理能力。
- diff只在变化时发消息，安静不等于断线，也不等于系统健康。另设连接状态、周期心跳或最后成功时间。
- 全变量对象是该次采集的聚合，不自动证明PLC扫描内原子快照；关键一致性可设计序号/时间戳核对，不能臆称库已实现。
- 不把LOGO VM地址表当SMART映射；不加入S7 Out写流程。
- 具体API以所用节点版本和@st-one-io/nodes7为准，不照搬plcpeople的所有回调接口；README中失效的doc/API.md链接不作为本包证据。

练习：为5个模拟标签选择消息模式，推算每秒消息数，并说明diff情况下如何识别过期数据。无硬件时使用本地构造数据，只验证消息逻辑，不宣称已通过PLC通信。

## 5. PyModbus：先确认版本，再抄方法签名

文档：https://pymodbus.readthedocs.io/en/latest/source/client.html

本次latest页面标题为4.0.0dev17，是开发版文档标识，不是本机安装版；未在本轮安装。使用时先读取本机版本，再匹配对应文档。当前所读签名：

```python
read_holding_registers(
    address: int,
    *,
    count: int = 1,
    device_id: int = 1,
    no_response_expected: bool = False
)
```

- address是零基地址；count是16位寄存器数，不是字节数；count/device_id按该签名为关键字参数。旧版本可能使用其他站号参数名，不能跨版本混搭。
- 先处理连接/请求异常，再检查返回对象isError()；成功后才能取registers，确认长度满足解码需求。
- 一个FLOAT32占两个寄存器。convert_from_registers(..., word_order="big")的word_order是寄存器顺序，不代表寄存器内字节顺序。
- 类型定义参考：https://github.com/pymodbus-dev/pymodbus/blob/dev/pymodbus/client/mixin.py （FLOAT32对应f与2寄存器）。dev分支会变化，生产使用需锁定版本。
- 保持寄存器与输入寄存器功能码不同；读错区或错误地址返回的“正常数值”不等于业务正确。
- 通用Modbus模拟设备可帮助测试上位机异常/解码，不运行SMART梯形图。

练习：为正常响应、异常响应、短数据、两种字序写测试案例；先用构造响应测试，不需写PLC。保留原始寄存器、解码结果、单位和质量，故障时不得用0冒充真实过程值。

## 6. mbpoll：命令末尾带值就可能写

README的语法是mbpoll [options] device|host [writevalues...] [options]。无writevalues默认读取，尾随数值会变成写值；不可把写例子误贴成只读诊断。

| 选项 | 本次核实含义 |
|---|---|
| -m rtu / tcp | 选择模式，默认TCP |
| -r | 起始编号，默认1 |
| -0 | 使用PDU零基表示 |
| -1 | 只轮询一次，不是地址改为一基 |
| -t 4 | 保持寄存器；4:float为32位浮点类型 |
| -B | 32位整数/浮点的大端字序；不是所有类型通用的字节交换开关 |

只读示意（占位符未配置，不执行）：

```text
mbpoll -m tcp -a <站号> -t 4 -r <PDU零基偏移> -0 -c <寄存器数> -1 <经授权的设备IP>
```

所有选项的数值是选项参数，主机之后不放writevalues。实际调用前按所装版本help复核、由用户确认地址与速率；本轮没有安装或连接。mbpoll不是商业Modbus Poll，也不是原modpoll的同名替代。

## 7. 撤回“西门子官方没有任何PLC库”

官方SIMATIC AX组织：https://github.com/simatic-ax
反证：https://github.com/simatic-ax/LAxisCtrl
许可：https://github.com/simatic-ax/LAxisCtrl/blob/main/LICENSE.md

LAxisCtrl是S7-1500/S7-1500T的PLCopen轴控制库，区分MC v9/v10；不是SMART库。README要求先登录GitHub registry，本轮不安装，避免违背“只装开源且不用登录”的要求。

LICENSE.md是西门子Royalty-Free条款1.4，包含针对部分源码的MIT条款和附加限制适用条件，不能把整个项目笼统标纯MIT；应按分发组成及具体条款核对。本包只留索引和范围，不转载源码。

官方LGF文档：https://www.ad.siemens.com.cn/download/documentdetail_12471.html （109479728，S7-1200/1500）。本次未确认官方LGF GitHub仓库，不能编URL；也不能把LGF的1200/1500版本直接导入SMART。

正确结论：本轮未找到西门子官方SMART完整工程解析/仿真项目；第三方SMART工程工具已在references/mcp-and-binary.md登记。其他PLC平台的官方库存在，但不能据此声称SMART适用。

## 8. GitHub连接后新增：python-snap7 3.6.0版本证据

本节于2026-11-26通过GitHub连接器读取README、pyproject、LICENSE和doc正文，再只读检查本机包元数据及API；没有创建连接、发PLC请求或升级软件。

仓库当时master提交：2aca5459cba0ce21d65f255882bcd562d86392f1。分支页以后会变化，以下是本次快照，不把master当发行标签。

- https://github.com/gijzelaerr/python-snap7/blob/master/README.rst
- https://github.com/gijzelaerr/python-snap7/blob/master/pyproject.toml
- https://github.com/gijzelaerr/python-snap7/blob/master/LICENSE
- https://github.com/gijzelaerr/python-snap7/blob/master/doc/plc-support.rst
- https://github.com/gijzelaerr/python-snap7/blob/master/doc/connecting.rst
- https://github.com/gijzelaerr/python-snap7/blob/master/doc/thread-safety.rst
- https://github.com/gijzelaerr/python-snap7/blob/master/doc/real-plc-testing.rst

### 不继续称当前包必依赖原生Snap7

本次pyproject版本3.6.0，README明确纯Python、Python3.10+，无需原生依赖；推荐s7导入，snap7是兼容导入。本机已装python-snap7=3.6.0，可导入snap7，接口签名已读取。旧版“C库Python封装/原生Snap7底层”只适合相应历史版本，不应作为3.6.0安装必要条件。仓库LICENSE正文为MIT。

本机实际签名（只读反射）：

```text
connect(self, address, rack, slot, tcp_port=102)
set_connection_type(self, connection_type)
set_connection_params(self, address, local_tsap, remote_tsap)
read_area(self, area, db_number, start, size, word_len=None)
db_read(self, db_number, start, size)
get_connected(self)
```

本机set_connection_type源码将1/2/3标为PG/OP/S7Basic，3是连接类型，不是“SMART仿真模式”。文档connecting中的TSAP例子明确不是通用默认值；不硬编码LOGO例子给SMART，也不推给nodes7。get_connected是连接状态接口，不能凭它判最近读取数据质量合格。

### 上游SMART支持声明与实测表不是同一层

plc-support.rst将SMART列Partial：“Basic Ethernet read/write works; advanced functions may be unavailable”。这比“完全未声明SMART”更明确，但不保证每个CPU/固件/方法。该文档的已验收硬件表只有1200 CPU1212C与1500 CPU1511F-1 PN及所列固件/库版本，不能把那两行13/13说成SMART真机通过。

README推荐s7commplus针对新1200/1500场景，不因此推荐为SMART通用替代；TIA PUT/GET启用/非优化DB步骤也不是SMART软件设置。只引用适用范围，保持SMART的数据区映射待验证。

### 并发、心跳与验收方法可迁移

- Client不是线程安全：同实例并发调用不推荐；选择一个客户端单调用队列/应用锁，或按可用连接资源分实例。不是简单开更多线程。
- thread-safety文档的心跳/auto_reconnect是上游当前实现资料；心跳本身发请求并消耗速率预算，回调可能运行在心跳线程。仅抄概念前先核对所装版本接口，不把心跳视作零负载。
- max_parallel是同连接中在途请求数，不是线程数，亦不证明业务原子快照。上游建议超时/断线时可串行多变量请求；具体参数存在与有效范围按安装版本和目标验证，不自动改配置。
- 真机验收文档默认只选smoke；写scratch与admin权限分开，不因可写就授权CPU启停。硬杀进程/掉电不能保证回滚执行，所谓“自动恢复”不是安全沙箱。
- 上游fixture是TIA SCL与DB1/DB2，不能直接作为SMART工程运行。可迁移“会话→已知读点→多读→重连→重复读取”的测试设计，但仅在用户授权的非生产设备执行，本轮未执行。

## 9. 新发现的第三方工程资料：dsh-plc-decode

https://github.com/taoziliyouchong/dsh-plc-decode
README：https://github.com/taoziliyouchong/dsh-plc-decode/blob/main/README.md
许可：https://github.com/taoziliyouchong/dsh-plc-decode/blob/main/LICENSE
元数据：https://github.com/taoziliyouchong/dsh-plc-decode/blob/main/package.json

本次通过连接器读到package版本0.3.1、MIT正文、Node要求^22.19.0或>=24.0.0、DSH>=0.2.1-alpha.1。main提交快照b3a30cf94fc653c8c1239092348efbed2ae4cafb。这里只核实README与元数据/许可，未安装或运行解码器，不把它说成已验证的本机工具。

README声明SH3头.smart工程与DEM头.smartlib的Node解码，包含块/指令/符号、LAD连线、地址使用、冲突与新旧对比。这是此前未收录的具体SMART工程资料，不是存储区通信库。没有本次可核实的.smartV3离线解密支持。

可迁移的工程解读纪律：
1. 按文件头和实际格式选解析器，不只按扩展名。
2. 保留原始记录、偏移、已确认/推断/未知助记符的区别；带问号名字不能冒充确认。
3. 工程对比按块、网络、符号与数据地址分层，不仅看文件大小。
4. 所谓地址“空闲”需包含间接寻址、库内存与预留；工具未覆盖不等于真空闲。
5. 原文件只读与产物零写入是两件事：README明示写解码报告/JSON/文本梯形图及状态，不能宣称全链路零写入。大小+mtime不足以证明字节完整，建议另加SHA-256核验。

README限制段承认库调用区的某些引脚实参无法解出；与工具列表的box-pins功能并存，采用保守边界：能解析某类盒不代表任意库盒的Slave/RW/Addr等已覆盖。上游说已用STL回归不等于本机验收；文字图不当Micro/WIN原生截图或厂商编译结果。

本轮不安装DSH宿主/插件：它的官方使用路径是DSH，未核实完整宿主免登录运行条件，也未验证独立WorkBuddy调用。本技能只吸收解读方法和来源，保留已有已装SMART只读CLI；不能凭插件MIT保证宿主、所有依赖和导出物也满足免登录/许可要求。

## 10. 验收分层

文档/许可可读 → 依赖可导入 → 协议能连接 → 已知点读值及质量正确 → 字序/缩放正确 → 现场长期稳定。每层独立记录，不用前一层替代后一层。3.4.0仅新增仓库资料核实与已有Snap7版本/API反射；未运行新项目、未读写现场PLC。
