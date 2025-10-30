# BTC 高频交易系统（v1）

本项目实现指示.md 中定义的高频交易演示系统。核心特性：

- **数据源**：Binance WebSocket 实时盘口与成交数据。
- **本地订单簿**：遵循官方快照 + diff 流程维护。
- **信号集合**：OBI、Microprice、Vol Spike、Donchian，阈值由 `config/capital.config.json` 控制。
- **成交撮合**：忽略滑点与手续费，使用 `best_bid/best_ask` 即时成交。
- **看板输出**：`run/` 目录内 `*.txt` 文件持续更新，供外部看板展示。
- **心跳与容错**：心跳文件记录系统状态，异常写入 `errors.txt`。

## 快速开始

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m src.main
```

运行前请根据需求调整 `config/capital.config.json`。

## 运行实时系统

```bash
python -m src.main
```

程序将：

- 连接 Binance WebSocket（深度 + 成交流）。
- 按 `time_resolution_ms` 频率计算信号并写入 `run/signal_board.txt`。
- 当综合评分越过闸值时，以 `best_bid/best_ask` 模拟成交，更新 `trade_log.txt`、`balance_board.txt`、`position_board.txt`。
- 实时刷新 `heartbeat.txt` 与 `errors.txt`，用于健康检查与容错诊断。

## 自检 / 测试

在无网络环境下，可运行内置自检脚本以验证资金闭合：

```bash
python -m src.selftest
```

脚本会通过模拟盘口与交易，检查 `equity = cash + position * last_price` 恒等式，快速验证撮合与会计逻辑。

## 目录结构

```
config/        # 交易与风控配置
docs/          # 说明文档
run/           # 实时输出（看板）
src/           # 源代码
```

## 主要组件

- `src/config.py`：配置解析与校验。
- `src/binance_ws.py`：WebSocket 客户端与重连。
- `src/order_book.py`：本地订单簿维护。
- `src/signals/`：指标计算与合成评分。
- `src/trading.py`：成交、仓位、账户管理。
- `src/persistence.py`：看板文件异步写入。
- `src/main.py`：系统入口，协调事件循环。
- `src/selftest.py`：本地资金恒等性自检脚本。

## 输出文件

所有写入均位于 `run/`：

- `trade_log.txt`：逐笔成交记录（默认 append）。
- `balance_board.txt`：账户权益 / 现金 / PnL 看板（覆盖写）。
- `position_board.txt`：当前持仓、均价、盯市盈亏（覆盖写）。
- `signal_board.txt`：最新指标值、复合评分与决策（覆盖写）。
- `heartbeat.txt`：事件计数、丢包、重连等心跳信息（覆盖写）。
- `errors.txt`：重连、漂移、自检异常等错误日志（追加写）。

根据需要可在 `config/capital.config.json` 调整写入策略与信号阈值。
