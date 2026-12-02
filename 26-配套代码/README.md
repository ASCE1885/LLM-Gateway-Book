# 第 26 讲：性能实验、压测器与配图

正文以 **2026 年 10 月历史汇总**为主要观察数据；本次修订完善判定、统计和复现记录，没有重新运行原 Linux 云端沙箱的整套资源基准。历史汇总、新版测试和本地冒烟分别保存。

## 文件与数据批次

| 路径 | 用途与边界 |
| --- | --- |
| `result_*.json` | 最初实验汇总，保留原样 |
| `recheck_2026-10/` | 十月历史复跑汇总与日志，正文的主要数据来源，保留原样 |
| `historical_harness_before_revision/` | 本次修改前的驱动与压测器快照；不能替代历史运行时没有保存的完整环境与原始样本 |
| `historical_summary.py`、`historical-summary.json` | 从两批历史文件重建展示值、保存公式与口径；没有重新执行基准 |
| `loadgen/` | 新版 Go 压测器，输出 schema 2 JSON，可另存逐请求 JSONL |
| `bench.py` | Linux 资源基准驱动，新结果写独立目录，不覆盖历史 |
| `mock/`、`gw-go/`、`gw-rust/`、`gw-python/` | 受控实验中的模拟上游与最小实现，本次未修改 |
| `smoke.py`、`validation_2026-11-22/` | 本机回环 HTTP/SSE 功能验证及原始结果，不用于产品性能比较 |
| `render_results.py`、`render_figures.mjs` | 历史数据图与两张方法图的绘制源文件 |

三份最小网关在正常请求路径上承担相近职责，异常、取消、超时、缓冲和 SSE 支持并不等价；它们不是可直接上线的完整网关。LiteLLM 有额外功能，不与最小实现组成等功能排名。

## 历史数据的读法

- 低负载差值为 `P50(代理) − P50(直连)`，不等于逐请求新增处理时间的 P50。每组 201 个历史样本，旧循环包含窗口终点。
- 历史 `rps` 是成功数除以发压及排空的全程时长，并已取整；不是计划到达率、窗口内完成率或稳定容量。
- 历史 CPU 成本由 `CPU百分比 / 100 / rps × 1000` 近似重建。数值单位可表示 CPU 毫秒/完成请求，或 CPU 秒/千次完成；输入已取整，不能据此声称精确 CPU 计时。
- 历史 RSS 在压测结束后单次采样。原字段写 `MB`，计算实际是 `/proc` 的 KiB 除以 1024，因此正文改标 MiB。进程树相加可能重复计算共享页，不能当峰值或独占物理内存。
- 旧分位数索引为 `floor(q × (n−1))`，新版使用 nearest-rank。没有逐请求历史样本，不重新计算或伪造旧分位数。
- `err=0` 只对应旧判定，不证明满足新版完整交付或时延门槛。正文的长流表保留旧 TTFT 字段作为该文本 mock 的首文本观测。
- 最初批次与十月复跑分别保存，不能混合平均分位数。缺少稳定观察时序、profiling 与完整环境锁定，不将变化直接归因为语言或 JSON 库。

在专栏根目录重新计算派生文件：

```sh
python3 26-配套代码/historical_summary.py
```

它只更新 `historical-summary.json`，不改原始结果。正文 CPU 值保留两位小数并标为近似，长流 P99 表取整到毫秒；原始精度继续保留在历史文件中。

## 新版压测器的契约

默认只验证本例的**单 choice 文本回答**：HTTP 200、`text/event-stream`、完整 SSE 事件及合法 JSON、无检测到的流内错误、完整 `[DONE]` 事件、非空文本、`finish_reason=stop`。`[DONE]` 和 `stop` 是本例接口与任务约定，不适用于全部流式协议。

先按空行组装事件，再合并多行 `data:`。支持 LF、CRLF、CR、初始 BOM、注释和 usage-only 事件；事件大小上限 1 MiB。未用空行结束的末尾事件不派发。收到完整结束标记后结束读流，不等待连接 EOF。`length`、缺少结束原因、工具输出等分别记录，不能只因有部分输出就算完整文本。

首内容计时只观察非空 `delta.content`：角色、心跳、usage、纯推理、工具增量不作为本例首文本。正常工具调用可能在另一个契约下成功，本压测器没有实现完整工具调用判定、回答质量评估或全协议 JSON Schema 校验。

输出分别记录 `protocol_complete`、`delivery_complete` 和 `timely`。未设置时延门槛时，`timely` 与对应达标速率为 `null`。设置门槛后，从计划时刻计时，必须完整交付且满足所有启用的门槛才通过；这只是文本与时延契约，不代表完整业务 SLO。

`-stream=false` 支持本例非流式文本契约，检查完整 JSON、单 choice、非空文本及 `stop`。非流式模式不提供首文本测量，也不接受首文本时限。

## 时间点、分母与窗口

逐请求 JSONL 中的时间均为相对同一单调时钟原点的毫秒偏移：`planned_ms`、`started_ms`、`headers_ms`、`first_text_ms`、`terminal_ms`。实际发起指进入客户端请求处理，不是网卡发送时刻；它后面仍包含客户端和连接处理。缺失点为 `null`。

| 输出 | 口径 |
| --- | --- |
| `counts.planned / started / not_started` | 计划、实际发起、未发起；开环记录每个计划机会，闭环计划数就是实际迭代数 |
| `protocol_complete / delivery_complete / delivery_failed` | 对已经发起的请求统计；未发起不冒充网关处理失败 |
| `latency_evaluated / latency_pass` | 启用门槛后的发起请求及通过数；失败交付不能通过时延契约 |
| `windows_seconds.arrival / full_run / drain` | 发起窗口、等待全部终态的全程、窗口结束后的排空 |
| `rates_per_second.*_in_arrival_window` | 发生在左闭右开发起窗口内的对应事件数 / 发起窗口秒数 |
| `delivery_complete_full_run` | 全部交付完成数 / 含排空的全程秒数；明确与窗口内速率分开 |
| `latencies_ms.*` | 数量 n、nearest-rank P50/P99；无样本时分位数为 `null` |

已见首文本但随后失败的请求仍进入首文本观测分布；完整交付耗时分布只含交付完成请求。`terminal_from_planned_all_started` 覆盖所有已发起终态，不代表它们全部成功。查看分布时必须同时查看数量、失败原因及覆盖范围。

开环使用 `[0,duration)` 计划窗口；20 RPS × 10 秒计划 200 次。默认最大发起迟到 100 ms、在途上限 10000，分别可用 `-max-start-lag` 和 `-max-inflight` 调整。迟到或满载时记录 `missed_schedule` / `generator_inflight_limit`，不等待空位。计划时刻到请求截止的默认预算为 120 秒，可用 `-timeout` 修改。

`generator_schedule_valid=true` 只说明没有记录未发起，不证明 CPU、网络或模拟上游有充分余量；它不是整场基准有效性的认证。该教学实现将记录保留在内存中，开环限制最多一千万次计划机会，不能据此认为压测器支持任意规模负载。大规模测试需要先测生成端自身能力并使用合适的记录方式。

## 构建、功能验证与资源基准

以下命令从**专栏根目录**运行。Go 模块声明最低 1.24.7；本次功能验证使用 Go 1.25.3。Python 驱动与离线检查仅用标准库，本次为 Python 3.9.6。

```sh
(cd 26-配套代码/mock && go build -o /tmp/mockup .)
(cd 26-配套代码/loadgen && go build -o /tmp/loadgen .)
(cd 26-配套代码/gw-go && go build -o /tmp/gwgo .)
(cd 26-配套代码/loadgen && go test -race ./...)
python3 -m unittest discover -s 26-配套代码 -p 'test_*.py' -v
python3 26-配套代码/smoke.py --bin-dir /tmp --output-dir /tmp/llmgw26-smoke-new
```

冒烟脚本临时启动本地 mock 和最小 Go 网关，检查直连开环、代理开环、代理闭环、非流式代理四条路径；结束时清理进程。输出目录中的既有结果不能覆盖，重复运行请使用新路径。默认教学 Key 仅用于本地实验，不是生产凭证。

Linux 资源实验还需要 `taskset`、`ps`、`/proc` 与两个允许使用的逻辑 CPU。驱动默认选择允许集合中的前两个，也可显式设置 `--load-cpu`、`--gateway-cpu`。macOS 等平台会明确拒绝资源实验，而非生成看似可比的替代数据。

如需包含 Rust、Python 与 LiteLLM，先准备相应运行环境：

```sh
(cd 26-配套代码/gw-rust && CARGO_TARGET_DIR=/tmp/cargo-gw cargo build --release)
cp /tmp/cargo-gw/release/gwrust /tmp/gwrust
python3 -m pip install -r 26-配套代码/requirements-benchmark.txt
python3 26-配套代码/bench.py overhead
python3 26-配套代码/bench.py throughput --duration 60s --repeat 3
python3 26-配套代码/bench.py realistic --rate 100 --duration 60s --repeat 3 --first-limit 1s --completion-limit 5s
python3 26-配套代码/bench.py bigbody
```

依赖文件按原 README 记录固定直接 Python 依赖，不是完整传递依赖锁。历史环境记录为 Intel Xeon 2.10 GHz、2 vCPU、Go 1.24、Rust 1.95、Python 3.11；未保存的 OS、容器配额、编译环境和宿主负载信息不能补造。新环境应另存完整依赖、工具链、镜像和硬件限制；不要将程序可构建等同于历史环境已经复现。

1 秒与 5 秒是显式门槛的演示值，按业务契约调整。仅测试部分实现可使用第二个位置参数，例如 `bench.py realistic direct,go --rate 100`。驱动每次重新启动上游和被测实例，检查端口占用及预热结果，按固定种子改变测试顺序，并用单调时钟采集窗口。默认写入 `runs/<UTC时间戳>/`，可用 `--output-dir` 指定尚不存在的目录。

每档保存请求 JSONL、schema 2 汇总、日志、环境和源码摘要、资源记录。CPU 使用未取整的进程树计数，窗口包含 loadgen 启动、发压、排空及写出；进程集合改变或计数倒退时返回未知。RSS 是结束时进程树相加；没有实现连续内存、队列、cgroup、CPU throttling 和峰值监控。源码摘要也不证明某个既有二进制确由该源码构建，需要按上述步骤构建并留存构建记录。

## 本次实际验证

- Go：15 组测试通过，包含 29 个 SSE 表格子用例；开启 `-race`。覆盖事件边界、多行、CR/LF、BOM、错误与截断、缺失结束原因、工具范围、结束后内容、体积边界、空样本、分位数、窗口/分母、门槛、超时及生成端漏发。
- Python：8 项检查通过，覆盖 CPU 原始计数、进程变化、无完成、禁止覆盖、历史派生值和非 Linux 防误运行。
- 本地 HTTP 冒烟：4 种路径通过，保存 63 条请求记录，全部满足本次显式的功能与时限断言。这里的时限只是功能检查条件，不能推导生产性能。
- 没有重跑 Linux 资源矩阵，没有新测 Rust/Python/LiteLLM 性能、真实模型、TLS、慢客户端、故障恢复或生产配额。历史结果不作新的有效性认证。

## 三张图与重新生成

| 文件 | 正文位置 | 处理 |
| --- | --- | --- |
| `26-压测链路与计时边界` | 实验设计后 | 新增；直连/代理路径、时间点与统计窗口 |
| `26-性能实测` | 结果小节原位 | 保留并重绘；低负载 P50 分布差值与近似 CPU 成本 |
| `26-开环闭环与容量判断` | 压测方法 | 新增；开环/闭环与容量判断依据，明确为示意 |

原图的内存、大请求体及长流负载结果继续保留在正文表格，没有直接丢弃。统计图采用从零开始的完整刻度，不使用断轴；图上的数值来自 `historical-summary.json`。三图参考宽度 150 mm、最小文字约 9.1 pt（统计图 9.5 pt），高度约 179–187 mm，PNG 宽 1772 像素、300 dpi，SVG 文字可编辑，无公众号标识。缩小版心或替换字体需重新校样。

统计图使用 Matplotlib；两张方法图使用 Node.js、`sharp`、`@napi-rs/canvas`。本次 Matplotlib 3.11.2 安装在临时目录，没有修改系统或项目运行依赖。渲染环境为 Python 3.12；默认字体使用已安装的 Hiragino Sans GB。

```sh
python3 26-配套代码/historical_summary.py
python3 26-配套代码/render_results.py /tmp/llmgw-ch26-preview
node 26-配套代码/render_figures.mjs /tmp/llmgw-ch26-preview
```

可用 `DIAGRAM_FONT_FILE` 指定 Matplotlib 字体文件；Node 脚本通过 `DIAGRAM_FONT` 指定字体族、`DIAGRAM_NODE_MODULES` 指定依赖目录。程序会覆盖本讲三份源图与 PNG，彩色/灰度预览和几何 JSON 写入参数目录。图源位于 `../配图/源文件/`，正文使用 `../配图/` 的 PNG。
