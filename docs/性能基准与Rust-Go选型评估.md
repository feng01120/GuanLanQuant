# 观澜 v1.2.0 性能基准与 Rust / Go 重写评估

> 结论先行：**不要整体重写，也不要用 Go 重写计算内核。**
> 实测单只 A 股「全量分析计算」= **893.5 ms**，其中 **92.2%** 花在短周期模型的逐日滚动重拟合 `ShortTermEngine.fit_validate`（823.9 ms）。
> 这是「Python 里循环调用小数组 numpy」的解释器调度成本，不是算力不够。
> 推荐路径：**阶段 1（纯 Python，算法层）→ 阶段 2（仅对 walk-forward 内核做 Rust/PyO3 扩展）→ Go 只在做常驻数据服务时才考虑**。
> UI 层（PySide6）与数据接入层（requests）**不需要也不能靠 Rust/Go「重编译」获益**。

---

## 1. 计算内核实测（合成数据，离线可复现）

环境：Python 3.12.11 / numpy 2.5.5 / pandas 3.1.1；样本 900 根合成日 K；每项跑 5 次取中位数。
命令：`python tools/bench_compute.py`（完整输出见 `reports/bench/compute_bench.md`）。

| 环节 | 中位耗时 ms | 占比 | 实现方式 |
|---|---:|---:|---|
| `technical.enrich`（900 根） | 43.59 | 4.9% | pandas rolling / ewm 向量化 |
| `technical.snapshot` | 6.65 | 0.7% | 取末值 |
| `technical.technical_dimension` | 0.08 | 0.0% | 标量打分 |
| `chips.chip_distribution` | 0.82 | 0.1% | numpy 直方图 + 衰减权重 |
| **`ShortTermEngine.fit_validate`（T+1/T+2 滚动样本外）** | **823.89** | **92.2%** | **逐日重拟合 Ridge + Logit(IRLS) + 历史类比 kNN** |
| `ShortTermEngine.predict` | 6.98 | 0.8% | 末行特征 × 三模型加权 + Platt 校准 |
| `LongTermEngine.forecast`（2600 路径 MC） | 11.52 | 1.3% | numpy 蒙特卡洛 + 分位 |
| **单只合计（纯计算）** | **893.54** | 100% | — |

- 40 只自选池串行纯计算约 **35.7 s**（不含网络与 SQLite）。
- cProfile（一次 `_analyze` 等价计算）tottime 前几名：

| 函数 | 调用次数 | cumtime | 说明 |
|---|---:|---:|---|
| `short_term.py:_logit_fit` | 1381 | 535 ms | 每次 7 轮 Newton，每轮 `column_stack` + 22×22 `solve` |
| `short_term.py:AnalogMatcher.forecast` | 1381 | 163 ms | 每步 `np.concatenate` 拼查询向量 + 全量距离 |
| `short_term.py:_ridge_fit` | 1381 | 134 ms | 每步重算 `X1.T @ X1` 正规方程 |
| `numpy.linalg.solve` | 7188 | 124 ms | 单次 ~17 µs，**矩阵本身很小**（22×22 / 23×23） |
| `numpy.linalg.lstsq` | 574 | 43 ms | Hessian 奇异时的兜底 |

解读：真正做矩阵乘加的时间（solve 124 ms）不到总耗时的 15%；其余是 **1381 次 Python→numpy 往返的固定开销**（`column_stack`、`clip`、`sigmoid`、`_var` 等被调用上万次）。1381 = 2 个周期 × 约 690 个逐日重拟合点（900 根 − min_train 180 − 预热窗）。

## 2. UI 与启动侧实测（offscreen，1560×980）

| 阶段 | 耗时 |
|---|---:|
| `import PySide6.QtWidgets` | 201 ms |
| `import pyqtgraph` | 919 ms |
| `import numpy` / `import pandas` | 177 ms / 609 ms |
| `import app.context + app.ui.main_window` | 377 ms |
| `QApplication` + `apply_theme` | 22 ms |
| `build_context()` | 83 ms |
| `MainWindow(ctx)` 构建 11 页 | 593 ms |
| `show()` 首帧 | 87 ms |
| 连续切 10 个页面 | 214 ms（约 21 ms/页） |

- 启动的大头是 Python 科学栈导入，不是业务代码；**`scikit-learn`（冷导入约 2.6 s）与 `scipy` 全仓没有任何 `import`**，v1.2.0 已从 `requirements.txt` 移除，安装体积与冷启动一起下降。
- 首屏之后的切页 21 ms/页、主题整窗重建（`_rebuild_ui`）在 1 秒内完成，体感瓶颈在「等数据」而不是「画界面」。

## 3. 三个候选方案怎么选

| 方案 | 动哪里 | 预期收益（有依据的估计） | 成本 / 风险 | 建议 |
|---|---|---|---|---|
| **A. 纯 Python 算法优化** | `short_term.py`：walk-forward 改为增量维护 `XᵀX`/`Xᵀy`（秩 1 更新），Logit 用上一日解 warm-start（1–2 步 Newton 即收敛）；`AnalogMatcher` 预构建窗口矩阵，去掉每步 `concatenate` 与重复切片 | 主要开销（调用次数）降一个量级，预计 fit_validate **824 ms → 150–250 ms**，单只 < 350 ms | 低；但属数值代码，需回归比对（新旧 hit/ic/权重 在 1e-6 或既定阈值内一致） | **先做**。零新语言、零打包负担 |
| **B. Rust 扩展（PyO3 / maturin，abi3 wheel）** | 只写一个 `walk_forward(X, y, cum, windows, min_train, horizons)` 内核函数：Ridge 正规方程、Logit IRLS、kNN 全部在连续内存里跑，一次 FFI 进出 | Rust 侧单步纯算力本就不是瓶颈，但去掉 Python 往返后预计 **824 ms → 20–50 ms**（单只 < 100 ms），40 只预热纯计算从 36 s 降到 ~4 s | 中：需给 Windows x64 预编译 `.pyd` 并打进 PyInstaller；需维护双实现一致性测试；团队要能维护 Rust | **阶段 2**，等自选池 > 20 只、或要做「全市场 5000 只离线打分」时再上（5000 × 0.89 s ≈ 74 分钟串行 → Rust 20× 后约 3.7 分钟串行，加进程池可再除核数） |
| **C. Go** | ① 进程内计算走 c-shared + cgo/ctypes：每次跨界 5–20 µs，工具链与交叉编译比 PyO3 繁琐，收益不比 Rust 高；② 把多源抓取/熔断/重试/缓存做成常驻 sidecar（HTTP / Unix socket） | Go 的强项是并发与网络。但当前预热 1–3 分钟里，CPU 只占 36 s，**网络等待才是大头**；若做 sidecar，需要把 5 个数据源与 SQLite 都搬过去，等于重写数据层 | 高：跨进程协议、双份缓存、打包与运维复杂度都上一个台阶 | **暂不立项**。只有在「常驻服务 / 多设备共享 / 定时无人值守采集」成为真实需求时，才用 Go 写采集网关；不在进程内做数值内核 |

### 为什么 UI 与数据层不重写
- 重写 UI = 重写 11 个页面 + 图表 + 主题系统（约 5 千行 PySide6），Rust/Go 没有同等级的桌面控件生态，投入产出比最差。
- 数据层耗时在网络 I/O 与接口限流，换语言不会让东财/腾讯的接口变快；这部分应该用「并发 + 限速 + 缓存」解决（Python 线程池已够）。

## 4. 落地顺序与触发条件

1. **现在（v1.2.x）**：保持 Python；已有 `tools/bench_compute.py` 作为改动前后的同一把尺子。若继续优化，先做方案 A，并要求：
   - `pytest` 或脚本比对优化前后 `fit_validate` 的 `hit / ic / weights / prob` 一致（允许浮点末位误差）；
   - 基准里单只合计目标 **< 400 ms**。
2. **触发做 Rust 内核（B）的任一条件**：
   - 自选池常驻 > 20 只且首屏「等待预热」> 10 s；
   - 需要全市场截面打分（每日收盘后给 5000 只出六维分）；
   - 单只合计优化后仍 > 400 ms。
3. **触发 Go sidecar（C）的条件**：
   - 需要 7×24 无人值守、多终端共享同一份实时缓存；
   - 数据源扩展到 10+ 个且要求进程级隔离与独立重启。
4. 不做的事：不用 Go/Rust 重写 UI；不为「重编译」而重编译（Python 是解释执行，没有可「重编译优化」的构建产物；PyInstaller 打包也只是冻结字节码，不提升运行速度）。

## 5. 复现

```bash
python tools/bench_compute.py                 # 计算内核基准 → reports/bench/compute_bench.md
QT_QPA_PLATFORM=offscreen python tools/ci_theme.py   # 双主题回归 + 蜡烛/量柱截图
QT_QPA_PLATFORM=offscreen python tools/ci_smoke.py   # 数据层 + 11 页面无头冒烟
```