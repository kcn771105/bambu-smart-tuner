# Bambu Smart Tuner 更新日志

> 版本号：**1.4.1**（当前）。下面按版本倒序排，旧内容保留是为了能查到每个问题是怎么被发现的。

## v1.4.1（2026-12-23）

**修复 0.2 mm 喷嘴优化后首层过低、喷头擦底板边缘的问题**

- **根因一：工程几何被二次按喷嘴缩放。** v1.4 的喷嘴等比缩放把工程里本来已经是 0.2 mm 喷嘴的层高 0.12、首层高度 0.10、线宽 0.22/0.25 又乘了一次 0.2/0.4，结果变成 0.06、0.05、0.11/0.12，喷头在首层离板近了一倍。现在只有规则库自己写入的 0.4 基线值才从 0.4 缩放；工程已有值、用户标定值从工程喷嘴起算，不再重复打折。起始 G-code 没丢，工程里的升 Z 指令仍然在；真正危险的是被缩掉一半的首层高度与线宽。
- **根因二：两卷耗材时三槽声明截断了机器槽。** `different_settings_to_system` 的真实布局是「工艺 + N 卷耗材 + 机器」，本工程有 2 卷耗材，应该是 4 槽。旧的更新函数固定写 3 槽，还把机器差异放进第 3 槽（实际是第 2 卷耗材的槽），并且 `ensure_array_key(..., 3)` 在写回时又按 3 项截断。现在保留原有槽数，只合并工艺槽和第 1 卷耗材槽，不往任何槽写机器键，机器设置与起始 G-code 完全保持原样。
- 回归测试覆盖 0.2 mm 喷嘴工程几何不被二次缩放、四槽声明保留、机器槽不被改；全量测试通过。用反馈的 2 耗材 0.2 mm P1S 工程回读验证：输出仍为 4 槽，机器值变更 0 项，机器键声明 0 项，机器起始 G-code 与原文件逐字节一致，层高 0.12 / 首层 0.10 / 线宽 0.22 / 首层线宽 0.25 保持不变。
- **同版本实际切片回归（Bambu Studio 2.9.2.65）**：52/52 项通过，覆盖 8 档模式、时长/基础、耗材/机型、支撑温度、熨烫、17 项特殊模式及批量；原文件与优化文件的机器配置、喷嘴和起始 G-code 一致，起始抬 Z 保留；批量 2/2，CLI `verify` 79/79 一致。实切额外修掉三处：`counterbore_hole_bridging=partially_filtered`、`fuzzy_skin=all_shells` 不是 Studio 2.9 的合法值，改用官方 `partiallybridge` / `allwalls` 并自动迁移旧工程；换机型加换喷嘴漏同步 `printer_variant` / `nozzle_diameter`；`batch` 漏调耗材另存。全量单测 625 passed, 3 skipped。此项是真实切片验证，不是实物打印。

## v1.4.0（2026-12-19）

这一版合并了作者 Rafael-Ikaros 的 PR #2（新的界面骨架：左侧导航栏、工作台分栏、顶部 KPI 卡、日志抽屉），并在他的 UI 上继续做完了下面五件事。

**1. 「又快又好」新档位（打印又快又好）**

界面档位从 7 个变 8 个，排在「均衡」后面。它不吃质量族的「全项减速」，也不吃草稿族的「丢墙丢密度」，只做「看得见的慢一点、看不见的快很多」：

| 部位 | 改动 |
|---|---|
| 层高 | ×1.1（略放大，直接省层数） |
| 填充 | 密度 ×0.8，图案改 `grid`（高速网格） |
| 外壁 / 顶面 | 速度 ×0.9 / ×0.92，加速度 ×0.9，顶面改 `monotonic` 单调走线，开启 `accel_to_decel_enable` 加减速平滑 |
| 内壁 / 稀疏填充 / 空驶 / 默认 | 加速度统一 ×1.2，空驶速度 ×1.2 |
| 时间预算 | `time_budget_pct = 5`（引擎按此守住时长上限） |

规则层是 `rules/BambuRules.json` 的 `modes.quick`；`core/modes.py` 里 `quick` 自成一族（`MODE_FAMILY["quick"]="quick"`），界面顺序在 `balanced` 之后；`core/support_model.py` 给支撑速度系数 0.78 / 接触面 0.60，`core/model_tuning.py` 墙圈上限 5 圈，命令行 `--mode quick` 同步可用。新增 `tests/test_quick_mode.py` 12 项：规则方向（只许提速的不许降速、只许降速的不许提速）、引擎实测 `quick` 比 `balanced` 时长指数更低。

**2. 推送 main 即自动发版 + 应用内在线升级**

`.github/workflows/release.yml` 增加 `push: branches: [main]` 触发：读 `core/version.py` 的 `APP_VERSION`，与 `rules/BambuRules.json` 的 `meta.version` 核对一致 → 取 `v<版本号>` 作为 tag → 远端已有同 tag 且指向同一提交就跳过（不会重复发版），没有就自动建 tag → 跑完整测试 → 构建 Windows 安装包与 zip → 发布 Release（带 `docs/发行说明-v<tag>.md` 作为说明）。客户端右上角版本号点击即可检查主线更新，检测到新版本后在界面内下载安装。

**3. 界面打磨（沿用墨蓝导轨 + 冷白面板 + 钴蓝强调，只做克制微调）**

原版骨架、配色与版式全部保留，动的只是「哪里糊、哪里挤、哪里抢戏」：

- 配色：浅色页底 `#F1F4F8 → #EEF2F7`、边框 `#E1E7EF → #E0E6EE`、正文 `#101A26 → #0F1823`、辅助文字 `#6B7C8F → #637588`；深色页底 `#0C1219 → #0B1118`、面板 `#121A24 → #111922`、边框 `#24303D → #23303D`、辅助文字 `#8698AA → #8A9BAE`。强调色不动（浅 `#1B4CC4` / 深 `#4C8DFF`），导轨选中底块 `#1E3450 → #1F3856`（深色 `#152435 → #16273A`），未选中导轨图标提亮一档（`#8598AB → #8CA0B4`）。
- 形状：卡片圆角统一 8px（KPI 条、结论卡、日志抽屉、覆盖卡、结果面板、下拉弹层、更新包列表），控件圆角 5px（主/次按钮、模式档位、输入框、下拉框），徽标与复选框 4px；滚动条 9px → 10px，滑块圆角 4px。
- 层级：选中页签颜色由正文黑改成强调色 `#1A44AE` 且 700 字重；主按钮字重 600 → 700；表头 700 字重、下边框由 `border_strong` 降为 `border`；参数行内边距 4px → 5px（密度不变，行间更松）。
- 收口：日志「错误 0 / 警告 0」按 `zero` 属性转中性灰（`ui/widgets/log_drawer.py::_mark_zero`），一排 0 不再抢红色；菜单补 1px 分隔线；下拉箭头 18px → 20px；状态栏左内边距 10px → 12px。
- 未动：左侧 56px 导轨宽度与选中指示条、KPI 三行结构、胶囊档位、说明页居中阅读列、参数表列宽与排序。`assets/app.png` / `assets/app.ico` 由 `tools/make_icon.py` 复现。

**4. 软件内加入 GitHub / B 站 / 抖音**

新增 `core/community.py` 作为唯一数据源：左侧导航栏「项目链接」菜单与「使用说明」页的「项目与作者」两处共用。GitHub 仓库 `kcn771105/bambu-smart-tuner`；B 站 UP 主 **柯南小鸟**，空间 UID `3546732222745220`，直达 `https://space.bilibili.com/3546732222745220`；抖音号 **47061211543（柯南小鸟）**，暂走站内搜索页 `https://www.douyin.com/search/47061211543`，拿到 sec_uid 后只改 `DOUYIN_URL` 一行。

**5. 修 bug**

5.1 放大字号时左栏信息被覆盖（粉丝反馈：主界面右上角放大字体后「机器与耗材…」版块被盖住；160% 时 17 处重叠，模式名被省略号吃掉）：

- `ui/main_window.py` `_fit_split()`：左栏最小/最大宽度随缩放系数增长（340→418、460→565 上限，且不超过可用宽度 42%）。
- `ui/widgets/mode_selector.py`：档位按钮从写死 4 列改成 `QGridLayout` 自适应列数——4 列放不下最长档位名时退成 2 列，8 个档位始终整行铺满。
- `ui/widgets/kpi_bar.py`：KPI 卡按当前字体与列宽算最小高度；「热床与风速」改单行「45 °C · 100%」；数值折行按不可断词块计算，`23/201` 不被折开。
- `ui/widgets/nav_rail.py`：页面按钮高度按实际窗口高度分配（扣掉工具区 + 余量），160% + 680 高不再把底部工具顶出 2px。

5.2 放大后整窗被压扁：窗口最小尺寸原来固定 1040×680，160% 时内容需要约 858px 高。新增 `_apply_min_size()`，缩放变化与首次显示后按 `minimumSizeHint()` 上调最小高度（不超过屏幕可用高度），并同步导轨 logo 槽与顶栏等高。

5.3 其它：参数覆盖页右侧说明文字溢出卡片右边框（`QTextBrowser` 改 `Ignored` 尺寸策略 + 关横向滚动 + 零宽断点）；导航栏 logo 槽与顶栏差 1px（`refresh()` 不再覆盖已同步的真实高度）；深色主题下说明页正文发黑（改用当前主题色板）。

**6. 复核轮修复（2026-12-19 第二轮：日志叠加 / 保存后基线漂移 / 喷嘴下拉累积）**

- **反复点「重新计算」警告越叠越多**：`LogDrawer.append()` 过去每次都累加警告计数，而每次优化（含拨动控件触发的静默重算）都会重新输出整段优化诊断。现在日志条目带归属标记，`run_optimize()` 在输出新一轮前调 `begin_run()` 丢弃上一轮 run 条目并重算徽标（`end_run()` 收尾，异常路径同样处理）；不属于某轮优化的日志（加载、保存回执、报告导出）保留原位置。连点 5 次重算后条目数、警告数、KPI 风险数与日志里「—— 优化完成 ——」的份数保持不变。
- **保存后重算把已优化结果当新原值再优化**：`on_save_3mf()` 会把优化值写进内存工程并刷新 `original_settings`（界面显示需要）。新增 `baseline_settings` 作为优化输入基线，只在加载工程时快照一次，`run_optimize()` 改用它。保存 → 重新计算得到同一组参数、同一改动数；再保存一次文件里的值也不再偏移。
- **工程喷嘴下拉越积越长**：非常规喷嘴（如 0.5 / 0.3 mm）每次加载都会 `addItem` 一条「工程值」且从不清理。现在加载前先移除带标记的临时行再查标配，换回标配（0.4 mm）时临时行消失，下拉最多只多一条。

已知：160% 缩放时窗口最小高度约 858px（1080p 可完整显示，768p 建议 100%–125%）；160% + 小窗口时左栏与参数表需滚动查看下方内容（不再重叠）。

**7. 修「优化后模型缺一个耳朵 / 被切成空壳 / 各种缺件」——几何规则把模型自动切成了螺旋花瓶模式**

现象：优化保存后模型少零件（典型是带把手的杯子少了把手「耳朵」）、或整个模型被切成单层薄壳、顶面/填充/支撑全没了、结构发脆。

根因（两条叠在一起）：

- 几何细调表 `core/geom_rules.py` 与 `rules/BambuRules.json` 的 `geometry_rules` 里有一条规则：条件 `open_top`（开口容器）→ 自动 `spiral_mode = true`；随后引擎 7.89 节按螺旋模式强制 `wall_loops = 1` 并关掉支撑。螺旋模式只能打「单外壁螺旋上升」的光面花瓶，不能有内墙/填充/顶面/支撑/独立附属件——任何带把手（耳朵）、壶嘴、底座的开口容器一开就丢件；封闭件被误判时更直接变空壳。
- `open_top` 的判据 `top_cap_ratio` 只看最高一段里水平朝上的面积。尖顶/收尖/低面数网格的最高一段可能是空的或只有斜面（朝上的面积≈0），于是闭合的圆锥、球极、兔耳尖等被误判成「开口容器」。

修复：

1. 几何层不再自动打开 `spiral_mode`：内置规则表与 `rules/BambuRules.json` 删除该条（139→138 条，已用 `tools/_sync_geometry_rules.py --apply` 同步）；`geom_rules.apply()` 增加硬闸——即使旧的自定义规则库里还留着这条规则也一律跳过。螺旋模式只在用户在「特殊模式」里显式选择时生效，既有配套逻辑（单壁 + 关支撑 + 警告）保持不变。
2. 开口容器判定加第二重佐证 `top_span_ratio`（`model_analysis.ObjectProfile`）：取 z 最高的那层薄片（阈值 `max(0.4 mm, 1% 高度)`）里全部顶点的 XY 包围盒面积 ÷ 整体 XY 包围盒面积。尖顶/球极只有顶点聚在一点 → ≈0；真正敞开的杯口/瓶口四周都有顶点 → ≈1。`is_open_container = top_cap_ratio < 0.15 且 fill_ratio < 0.5 且 top_span_ratio ≥ 0.2`，`ObjectProfile.tags()`、`shape_rules.classify()` 的 vase 原型、`geom_rules.GeomCtx.is_open` / `open_top` 条件统一采用这一口径（`COND_DESC` 同步更新）。
3. 兼容旧版本保存过的文件：旧版优化保存的工程里可能已经烤进了 `spiral_mode = 1`。引擎 7.89 现在区分来源——显式选择仍提示「你选了螺旋（花瓶）模式…」；工程原本带着的会诚实提示「这个工程文件原本就启用了螺旋（花瓶）模式（不是本次自动开启的）…如果这不是你要的效果请到特殊模式里关掉后重新计算」，并照旧配套单壁+关支撑（避免切不了片）。

验证：新增 `tests/test_open_container.py`（9 项）——闭合圆锥/UV 球不再被判开口；水密敞口薄壁杯仍被识别为开口容器；几何层在三档模式 × 六种模式下对圆锥/球/开口杯都不输出 `spiral_mode`；旧自定义规则里的 `spiral_mode` 被忽略；引擎对闭合圆锥保留多墙、不碰螺旋；`samples/shape_gear_small.3mf`（网格本身是开口筒）不再被自动切成单壁；用户显式选螺旋时配套项照常生效；旧文件带 `spiral_mode=1` 时给出「原本就启用」提示而非冒充用户选择。全量测试 499 项通过（2 skip）。

## v1.3.4（2026-12-04）

粉丝反馈：「我又搞了 2 份 3mf 文件测试，改支撑极好跟好拆都不生效，切片数值无变化」。

先自证：三档在引擎里本来就该有差别（同一份工程、质量档实测落盘值）

| 好拆档 | 顶间隙 | 底间隙 | 接触面线距 | 支撑底纹间距 | 接触面层数 | XY 间距 | 支撑熨烫 |
|---|---|---|---|---|---|---|---|
| 标准 | 0.12 | 0.15 | 0.70 | 2.5 | 3 | 0.80 | 开（线距 0.15） |
| 好拆 | 0.22 | 0.22 | 1.00 | 3.0 | 2 | 0.90 | **关** |
| 极好拆 | 0.30 | 0.28 | 1.40 | 3.5 | 1 | 1.00 | **关** |

差别是真的，但落到用户手上会被四件事吃掉 —— 这版逐个堵掉。

**1. 取消「按模型形状自动微调」= 支撑整个失效（主要根因）**

`ui/main_window.py` 里 `profile = self.model_profile if (self.chk_shape.isChecked() and ...) else None`，而支撑几何判定（`rules_engine.py` 7.761）与密度/间隙/好拆档（`tune()`）两道门都是 `if model_profile is not None`。

也就是说：用户把「按模型形状自动微调」勾掉（这个勾选本来就是给尺寸/壁厚那套微调准备的，跟支撑没关系），**支撑下拉两档全部变成装饰品** —— 判定不跑、开关不动、顶间隙还是 0.2，切「极好拆」切片数值当然一点不变。

- `optimize()` 新增 `support_profile` 参数，支撑两块改用它，与形状微调解耦；界面恒传 `support_profile=self.model_profile`，CLI 与老调用方不传时退回 `model_profile`。
- 实测（`model_profile=None`、`support_profile` 有值）：极好拆照样写 `enable_support=1`、`support_top_z_distance=0.28`。

**2. 支撑没开时，好拆档没有落点，结论卡一个字不说**

几何判定认为「不需要托」时支撑是关着的，好拆档的参数确实无处可写。以前结论卡只字不提，用户切到「极好拆」再看切片 —— 数值当然没变。

- 现在结论卡直接写：「支撑没开，「max」好拆档的参数这次没地方写；想让支撑更松，先把「支撑」下拉选成「一定要加」。」

**3. 结论卡只写「放大到 1.5 倍」，用户没法对着 Studio 核对**

- 写入成功后结论卡补一句实际数字：「好拆档（max）已写入：顶间隙 0.3、底间隙 0.28、接触面线距 1.4、接触层数 1、XY 间距 1.0、支撑样式 tree_slim、支撑底纹间距 3.5、支撑熨烫已关。」—— 拿着这几个数去 Studio 的支撑页 / 切片结果里一比就知道生效没生效。

**4. 好拆档本身力度不够（「选了极好拆还是掰不动」）**

用户第二轮反馈：「选择好拆并不好拆」。旧版好拆档只动四个旋钮（顶间隙、底间隙、接触面层数、线距 ×1.2/1.4），而且顶间隙被 `max(0.12, …)` 的下限钳住 —— 薄层高（0.12~0.16）时 ×2 也只有 0.24，几乎等于没调。真正让支撑「掰不动」的几项一个都没动：

| 旋钮 | 旧版好拆档 | 现在 | 为什么管用 |
|---|---|---|---|
| 顶间隙 | ×1.5/×2，下限 0.12 | 再给**绝对下限 0.22/0.30** | 薄层高时只有绝对值才拉得开 |
| 接触面线距 | ×1.2/×1.4，上限 1.0 | 下限 **1.0/1.4 mm**、上限抬到 2.0 | 线距 = 接触面实心占比的总开关，比减层管用得多 |
| XY 间距 | 不动 | **+0.10/+0.20 mm**（上限 1.6） | 柱体贴着侧壁时整块是一体的，先掀侧面才起得来 |
| 接触面层数 | −1 | easy −1、**max −2**（最少 1） | 接触面越厚越像焊在一起 |
| 支撑样式 | 不动（细高比≥3.5 一律 tree_strong） | easy → **tree_hybrid**、max → **tree_slim** | 加粗树干本身就是要掰断的那段 |
| 支撑底纹间距 | ×1.2/×1.4 | 不变（2.5→3.0/3.5） | 支撑内部更空，整块更好端住 |
| **支撑熨烫** | 质量档照开（流量 10%、线距 0.15） | 好拆档 **`enable_support_ironing=0`** | 熨烫把接触面压成一片，表面漂亮但最难起头 |

- `core/support_model.py`：`EASE_FACTOR` 加第 5 项 `xy_add`；新增 `EASE_MIN_Z`（顶/底间隙绝对下限）与 `EASE_MIN_IFACE`（接触面线距下限）；层数修正由 `layer_cut` −1/−2 给出；`support_style` 按档降级；质量档的好拆档关闭支撑熨烫。
- `SUPPORT_KEYS` 补 `enable_support_ironing` / `support_ironing_spacing` / `support_ironing_flow`：老工程里没有这几个键，不进白名单会被 `skip_missing` 静默丢掉 —— 这也是「关熨烫」一开始没生效的原因。
- 结论卡把 XY、接触层数、支撑样式、熨烫状态一起列出来（`rules_engine.py` 的 `_lbl` 表 + `支撑熨烫已关`）。
- `core/ironing.py` 的提示文案改成「表面熨烫（模型顶面）：跟随工程原设置…支撑熨烫另由好拆档决定」，避免和支撑熨烫混为一谈。

**另外两件顺手核过的事（都能对上，列出来省得再怀疑）**

- `different_settings_to_system` 声明链完整：实测「工艺 47 项」里含 `enable_support`、`support_style`、`support_top_z_distance`、`support_bottom_z_distance`、`support_interface_spacing`、`support_base_pattern_spacing` 等，Studio 打开会采用文件里的值，不会被预设覆盖回去。
- 端到端 save → reload 验证：三档各自再读回来，顶间隙 0.12 / 0.22 / 0.30 一致。

**版本差异提示**：1.3.2 及更早的包有「工程里 `enable_support=0` 就一个支撑参数都不写」的老毛病（1.3.3 修的），用那些版本切好拆档，切片数值确实不会有任何变化。这版四条全部改在 1.3.4 内（同版本号内补强，不另起版本）。

新增 `tests/test_v134_fixes.py` 9 条：支撑与形状微调解耦 3 / 结论卡数字 3 / 界面层取消勾选仍写支撑 1 / 八旋钮联动 1 / 极好拆严格更松 1。

## v1.3.3（2026-12-04）

粉丝实测反馈：「优化完，支撑不起效」；另外「UI 还要原来的样子（1.3 版本那个 UI）」。

**1. 支撑算了要托，却一个参数都没写进工程（就是「优化完不起效」）**

- 根因在 `core/support_plan.py` 的 `decide()` 第 1 步：

  ```python
  if user_enable is False:          # 工程里 enable_support=0
      return SupportDecision(False, {}, reasons)   # 直接返回，ops 为空
  ```

  几乎每个从 Studio 存出来的工程，`enable_support` 都是 `0`（Studio 的出厂默认）。旧逻辑把它当成「用户明确说了不要支撑」，于是几何怎么算都是白算：结论卡写着「需要支撑」，`write_values` 里却没有 `enable_support`，Studio 打开依然是关的 —— 用户看到的就是「优化完，支撑不起效」。

  拿真实工程量了一遍（`_diag_support.py`）：高 54.3mm、悬垂 643.7mm²、上部悬垂 581mm²、桥接 28.9mm、占比 4.8% —— 几何上明确要托，被那一行 `return` 吃掉。

- 改法：只有「原本关着 **且** 几何也不需要托」才保持关闭；几何需要托就按几何打开，并在结论里写一句「工程里原本关着支撑（多为 Studio 默认值），但几何上需要托，已按几何打开；不想开就把「支撑」下拉选成「关闭」」。
- 实测同一个工程：`enable_support = 1`、`support_style = tree_strong`、`support_top_z_distance = 0.14`、`support_threshold_angle = 30`，落盘回读确认写入成功。

**2. 判定阈值回调（v1.3.1 收得太紧，小件该托的不托）**

| 键 | v1.3.1 | v1.3.3 | 为什么 |
|---|---|---|---|
| `low_overhang_weight` | 0.5 | **0.6** | 下部悬垂（贴床那一层的外扩）离喷嘴近、真正需要托的比例更高 |
| `ratio_min_area_mm2` | 150 | **120** | 升角判据要求的最小上部悬垂面积，150 把小件挡在门外 |
| `bridge_min_area_mm2` | 20 | **12** | 20mm² 让 30mm 以上的细边被当成「可忽略」 |

占比判据同时收紧成「只在上部悬垂自己够一片时才算数」（`overhang_ratio >= 阈值 and hi_area >= ratio_min_area`），避免底座外扩把比例顶过线、把小件误判成要托。

**3. 界面回到 1.3 的样子（功能修复全部保留）**

- 顶部配置区回单列自上而下堆叠（v1.3.2 的两列布局撤掉）；窗口最小尺寸仍是 `1040×680`。
- 结论卡标题右侧的「收起 / 展开」撤掉，行详情条也不占位 —— 两者都在 v1.3.2 加、v1.3.3 撤。
- 保留的：参数表列宽自适应 + 横向滚动 + 末列 90 分位、**双击任意行看整行全文**（`A－`/`A＋`/`复制全文`）、单元格悬停提示、结论卡可滚动 + 放大窗、整窗 `Ctrl+=`/`Ctrl+-`/`Ctrl+0` 与右上角 `A±` 缩放、规则库预览表「前 3 项 + 共 N 项」。
- 分隔条比例 `[380, 600]`：单列配置区内容约 690px，给 380 让「机器与耗材 + 想怎么优化」看一半以上，剩下的让给参数表。

**4. 打包方式由单文件改为目录版（onedir）—— 单文件 exe 起不来**

- 现象：v1.3.2 的 onefile exe 双击后窗口只有一行 `Fatal error detected`，`%TEMP%` 下连 `_MEI` 目录都没建出来。
- 定位：造 console+debug 版跑，bootloader 死在给临时目录套自定义 DACL 这一步 —— `LOADER: initializing security descriptor from string: D:(A;;FA;;;S-1-5-21-...-1001)` → `[PYI-xxxx:ERROR] Could not create temporary directory!`。PyInstaller 5.13.2 与 6.22.3 两代 bootloader 表现一致；`.toc` 逐文件对比（220 个文件）与能正常启动的 v1.3.1 完全同构，只有 3 个体积差异（PYZ / app / BambuRules.json），说明与代码、资源无关，是解压路径本身的问题。
- 改法：`BambuSmartTuner.spec` 改 onedir（`EXE(exclude_binaries=True)` + `COLLECT`），产物 `dist/BambuSmartTuner/BambuSmartTuner.exe`，依赖在同级 `_internal\`。onedir 不创建 `_MEI` 临时目录，绕开这条路径，顺带启动更快、杀软误报更少。
- `build_exe.ps1` / `pack_release.ps1` 同步改：产物目录整体分发，规则库/定位表/收款码仍额外放一份在 exe 同级，方便就地改。

测试 `482 passed, 2 skipped, 224 subtests passed`。无参数语义变化（只有支撑判定的默认阈值与「工程默认关」的处置变了）。

## v1.3.2（2026-12-04）

用户反馈：「参数那个看不全了你解决一下其他的你看看还有没有不对的」。
沿着「看不全」这三个字把整个界面量了一遍（`_ui_audit.py` 逐表比对「列宽 vs 该列最长文本」），一共七个地方有问题。

**1. 参数对比表：长文本被省略号吃掉，而且永远出不来横向滚动条**

- 根因（最要命的一条）：7 列列宽合计 `901px`，表格视口也是 `901px` —— **恰好相等**。「Studio 里在哪」列本该放 434px 的文字只有 168px，「调整依据」本该放 2477px 只有 243px，全被 `ElideRight` 截成「…」。列宽合计不超视口，Qt 就永远不显示横向滚动条，用户连「拖一下看全」的机会都没有。
- 改法：
  1. `setStretchLastSection(False)`，0–4 列改 `Interactive`，由 `_autosize_columns()` 按内容定宽并设上限（`{0:210, 2:96, 3:130, 4:150}`）。末列「依据」的宽度取**所有行宽度的 90 分位**，不是最长那条 —— 最长一条 870px（一百多字），按它铺开得横拖两千像素才读得到，等于把「看不全」换成「看不懂」。实测 90 分位 506px：九成行的依据整句可见，剩下的一成双击看大窗。空间富余时末列撑满（右边不留空白），不够就按需加宽 → 横向滚动条出现（1440 宽下可拖 188px，最窄 1040 下可拖 485px）。绝不把它钳在「视口 − 前 6 列」：一钳，合计正好等于视口，Qt 认为放得下，长文本继续被省略号吃掉、滚动条也不出现 —— 那就是原来那个 bug。
  2. 列宽重算挂在防抖计时器上（`table` / `rp_table` 的 `Resize` 事件 → 120ms 单发 `QTimer` → `_on_col_resize`），拉窗口、拖分隔条都会重排。
  3. 没走「整表折行」这条路：实测折行后 225 行每行变 50px，一屏只剩三行，比截断更「看不全」。

**2. 一行的完整内容没有出口 —— 新增详情条 + 可缩放大窗**

- 选中任意一行，表格下方详情条（`QPlainTextEdit#rowdetail`，只读、44–86px）摊开这一行的全部内容：参数名 / 键名 / Studio 位置 / 搜索词 / 归属 / 原始值 / 优化后 / 写入或不写入的原因 / 调整依据。选中分组行自动清空。
- 双击任意行 → 独立大窗（`_build_text_dialog`，820×460），`A－`/`A＋` 调字号（10–26pt）、`复制全文`、行内自动折行。
- 单元格全部加 `setToolTip(全文)`，鼠标悬停就能看。

**3. 规则库预览表（231 行）同样被截**

- 枚举列以前把前 8 个取值全列出来（「monotonic / monotonicline / rectilinear …」385px），现在前 3 个 + `… 共 N 项`。
- 列宽同样改成「0–3 按内容 clamp + 第 4 列吃剩余」，双击任意一行看整行全文。

**4. 几处「一行堆太多控件」把窗口最小宽顶到 1280+，小屏装不下**

- 顺手量出来：窗口 `minimumSizeHint` 是 **1293×807**。原因是「② 机器与耗材」组里两个勾选框文案分别 406px / 313px（正文里塞了括号解释），加上规则库预览页那排 6 个下拉 + 6 个标签 + 2 个按钮（合计 1287px）。
- 改法：
  1. 两个勾选框正文缩短（「按模型形状自动微调」「接缝做斜接（圆柱/圆管）」），括号里的解释挪进 `setToolTip`；
  2. 预览页 6 个下拉统一 `setMinimumContentsLength(8)` + `AdjustToMinimumContentsLengthWithIcon`，最小宽 96；
  3. 预览表 `setSizeAdjustPolicy(AdjustIgnored)` —— 不再按 5 列内容算整页最小宽度；
  4. 窗口最小尺寸 `1180×720` → **`1040×680`**。
- 结果：`minimumSizeHint` 1293 → **1114**，1280×800 的笔记本不用再顶着屏边。

**5. 纵向空间：顶部配置区两列化 + 结论卡可折叠**

- 顶部配置区从单列 `QVBoxLayout` 改成 `QGridLayout` 两列（文件区 +「② 机器与耗材」左列，「③ 想怎么优化」右上），内容高度 **688px → 468px**。
- 「优化完会是什么样」标题右侧加「收起 / 展开」，折叠时整卡压到只剩标题一行（`brief_box.setMaximumHeight(标题高+30)`），把高度让给参数表；状态写进 `QSettings("ui/brief_folded")`，下次打开保持。
- 结论卡高度上限 420 → 300（折叠功能接管了「给表格让地方」这件事）。

**6. 其它两张表按行数选策略**

- 逐件明细 / 推导复核 / 真机同步：行数少（十几行），改 `setWordWrap(True)` + `setUniformRowHeights(False)`，长路径整句折行显示，不再截断。
- 参数对比表行数多（225+），保持单行 + 横向滚动（理由见第 1 条）。

**7. pytest 收集期被 `_upload_github/` 干扰**

- 现象：`import file mismatch: imported module 'test_core' has this __file__ attribute …` + `Interrupted: 10 errors during collection`。
- 根因：`.gitignore` 里排除的 `_upload_github/tests/`（网页上传副本）与本工程 `tests/` 有同名模块，pytest 按裸文件名入库。
- 改法：新增 `pytest.ini`，`testpaths = tests` + `norecursedirs = _upload_github _upload build dist release shots _tts _video .dsh-pilot .git`。

**测试**：`482 passed, 2 skipped, 224 subtests passed`（v1.3.1 是 457+2）。新增 `tests/test_v132_fixes.py` 25 条：参数表列宽 4 / 详情条与大窗 6 / 结论卡折叠 4 / 小屏布局 4 / 规则库预览表 5 / 版本 2。

**兼容性**：无参数语义变化，规则库 JSON 只改了 `meta.version`；旧工程文件、旧自定义预设照常读。截图脚本 `_shot_ui.py` 保持「输出不能是 .3mf」的守卫。

## v1.3.1（2026-12-04）

三条反馈，逐条对上。

**1. 结论卡看不全（无法滚动查看「优化了什么」）**

- 反馈原话：「这边好像有个BUG，无法滚动查看优化了什么」。
- 根因：`ui/main_window.py` 的结论卡是**钉死高度**的 —— `lbl_brief.setFixedHeight(212)` + `brief_box.setFixedHeight(244)`，`_fit_brief` 里还有个 `min(360, need)` 的钳位。文字一多就超出 212px，QLabel 不会滚、不会换行溢出提示，超出的部分直接被裁掉，最后一个字都看不到。
- 改法（四处）：
  1. `lbl_brief` 放进 `QScrollArea`（`brief_scroll`，`widgetResizable=True`，横向永不出现，纵向按需要），文本框不再有固定高度上限，文字多了就滚；
  2. `_fit_brief()` 重写：用 `heightForWidth(视口宽度)` 量出**真实需要的高度**，文本框按这个高度撑开，滚动区高度 = `min(需要+2, 420)` 且不低于 96 —— 结论短的时候和以前一样紧凑，长的时候在自己框里滚，不会把下面的对比表顶没；
  3. 窗口 `resizeEvent` 里重算一次：拉宽窗口后文字会重新折行，高度跟着重算，不会出现「宽了但高度还是按窄的时候算」的空白；
  4. 卡片标题右侧多一行小字提示：内容超出时自动变「↑ 内容超出，可滚动或点放大查看」。

**2. 页面上的配置能放大**

- 反馈原话：「页面选择配置那部分能放大吗」。
- 这条分两层做：
  - **整窗缩放**：`Ctrl+=` 放大 / `Ctrl+-` 缩小 / `Ctrl+0` 复位，或点右上角 `A±` 直接选 80/90/100/110/125/140/160%。实现是 `ui/style.py` 新增 `scaled_qss()`，把 QSS 里所有 `px` 数值（字号、内边距、圆角、边框）按比例一起缩放，再配合基础字号 `10pt × 倍率`；布局交给 Qt layout 自适应，所以文字和控件一起变大，不会「字大了按钮没变、标题被截一半」。倍率存在 `QSettings("Bambu Smart Tuner")` 里，下次打开还是这个大小。
  - **结论卡单独放大**：卡片右边「放大查看」按钮（或双击结论文字）弹一个 1000×760 的独立窗口，字号 90%~200%，`A＋`/`A－`/`100%` 三颗按钮 + `Ctrl+滚轮`，右下角「复制全文」把纯文本塞进剪贴板，方便贴到群里问人。

**3. 支撑自动开启不准**

- 反馈原话：「支撑的自动开启不是很准确」。
- 根因三条，全在 `core/support_plan.py`：
  1. **下部悬垂等量顶替上部**：`hi_area > 1e-6 else overhang_area` —— 只要悬垂全落在模型 60% 高度以下（底座外扩、法兰、加强筋），`hi_area` 是 0，代码直接回退成「全部悬垂面积」，等于把踩在板上的外扩面当成会塌的上部悬垂。5 cm 的小件就这么长出支撑。
  2. **占比判据没有绝对量下限**：小件表面积小，100 mm² 的悬垂就能算出 8% 占比，6% 门槛一过就开支撑。
  3. **桥接判据只看跨度**：一条 40 mm 长的细边（面积 8 mm²）也会把整件判成「必须托」。
- 改法：
  1. 上部悬垂全算、下部悬垂按 `low_overhang_weight`（默认 0.5）折算，两个数分开写进结论（「上部悬垂 420 mm²、下部悬垂 180 mm²（按 0.5 计权 → 510 mm²，门槛 300）」）；
  2. 占比判据加 `ratio_min_area_mm2`（默认 150 mm²）下限 —— 面积不够时占比再高也不算；
  3. 桥接判据加 `bridge_min_area_mm2`（默认 20 mm²）下限 —— 细边不再触发；
  4. 修掉一段**自相矛盾的说明**：以前同一份结论里会同时出现「需要支撑：上部悬垂面积超过门槛」和「忽略小悬垂面：不值得为它单独长支撑」。现在只有面积判据过线时才顺手忽略零散小悬垂，被占比/桥接触发时明确写「保留全部悬垂面」；`support_remove_small_overhang` 也改成由几何决策产出，不再被规则库默认值盖回去；
  5. `core/rules_engine.py` 把这层判定接上模式判定角（`_mode_support_angle`）—— 以前引擎在形状层已经算好了精细 20°/超精细 15°/草稿 35°，但支撑开关那一步没传进去，几何层还在自己按 40° 判。
- 三个新阈值都写进 `rules/BambuRules.json` 的 `support_policy`，觉得还偏保守就调大 `min_overhang_area_mm2`（调大 = 更少加支撑）。

**测试**：`457 passed, 2 skipped, 224 subtests passed`（v1.3 是 431+2）。新增 `tests/test_v131_fixes.py` 26 条：支撑判据 11 条（下部外扩不开、小件高占比不开、细边不算桥接、真悬垂仍开、计权生效、说明不矛盾、用户关着永不动、模式角透传、规则库阈值生效）、结论卡滚动与放大 9 条、整窗缩放 6 条。

**兼容**：v1.3.1 与 v1.3/v1.2 的 3mf 完全兼容，只改了「怎么判」和「怎么显示」，没改写入的键集合。

## v1.3（2026-11-29）

这一版只做四件事，全部来自试用反馈。

**1. 支撑：不再「我给你加上了」**

- 反馈原话：「我模型可以不用支撑打印，但是他还是给我加上了支撑，后面我手动关闭的支撑」。
- 根因：`core/support_plan.py` 判据只有一条 —— 悬垂面积占比 ≥ 6% 就开，而且**开的时候完全不看你在工程里关没关**。一个 5 cm 的小件，悬垂面积 300 mm² 就够触发 6%，其实完全能自己站着。
- 改法（三处）：
  1. 判据换成「绝对量优先」：上部悬垂面积 > **300 mm²**、最长桥接 > **30 mm**，两项任一成立才判需要支撑，占比只在超大件上兜底（`rules/BambuRules.json` 的 `support_policy` 里可改）；
  2. 你在 Studio 里把支撑关掉了 → 这一档**一律不打开**，只在日志里提示「几何上有悬垂，塌了再把下拉选回自动」；
  3. 支撑关着时不再写密度/间隙/形态那一堆键 —— 以前保存后「写入核对」里会多出一排无效项。
- 下拉也换了人话：`自动（悬垂少就不加）` / `一定要加` / `一定不加`，底下多一行说明当前这一档到底看什么。

**2. 耗材：保存后不再被换回「通用耗材」**

- 反馈原话：「我选择的是我的耗材参数，然后保存打开后，它自己选择的是通用耗材参数，它的耗材流量比和我的耗材流量不一样」。
- 根因两个叠在一起：
  1. `core/machine_sync.py` 换机型时会用系统预设名替换 `filament_settings_id`，你自建的「多彩屋petg」在系统预设里找不到，就换成了别的牌子；
  2. `different_settings_to_system` 第 1 槽里没有 `filament_flow_ratio` —— 这个键不声明，Studio 打开时按预设回填，你手调的流量比就没了。
- 改法：①自建耗材（Bambu Studio 的 user 目录里能查到同名文件的那些）**保持原名不动**，并额外检查它的父预设认不认当前机型，不认就提前警告；②新增 `FILAMENT_PIN_KEYS`，把 `filament_type / filament_flow_ratio / filament_max_volumetric_speed / filament_density / filament_cost / nozzle_temperature_range_low|high` 一并钉进耗材槽声明。

**3. 界面：从「工程师控制台」改成「三步走」**

- 顶部一条：左边说这是什么，右边三个胶囊 `① 打开 3mf` `② 核对机器与耗材` `③ 保存新 3mf`。
- 卡片标题改成人话：`① 打开工程文件` / `② 机器与耗材 · 已自动识别，可以改` / `③ 想怎么优化` / `优化完会是什么样（人话版）`。
- 视觉：底色 `#f4f6fb`、卡片圆角 14px、卡片标题降为小号标签、输入框统一加高、只有「开始优化」是实心蓝按钮、其余是浅蓝次级按钮；表头加深、滚动条变细、页签选中项变蓝加粗。
- 结论卡高度改成**按文字实际需要自动撑开**（以前固定 196px，字号一放大就会截掉最后一行）。

**4. 速度优先：做成一档模式**

- 反馈原话：「有些东西不需要那么精密，只需要速度」。
- 先做过一个独立的「取向」下拉（速度/平衡/精细），后来按用户要求撤掉——两处都能调速度，用户会混。现在它只是 `③ 想怎么优化` 里的一档单选：**强度优先 / 表面质量优先 / 均衡 / 速度优先 / 快速草稿 / 精细 / 超精细**。
- 动作（`rules/BambuRules.json` 的 `modes.speed.ops`，14 项）：层高 ×1.2、墙数 2、填充 ×0.6（最低 8%）、改 grid、顶壳 ×0.75 / 底壳 ×0.8（最低 3）、外壁 +25%、内壁 +35%、填充 +35%、内部实心 +30%、顶面 +20%、空驶 +15%、外壁/内壁加速度 +20%。
- 与「快速草稿」的区别：草稿只放大层高、填充不动；速度优先是「少层数 + 少料 + 全面提速」。
- 代码侧（`core/modes.py`）：`MODE_FAMILY["speed"]="draft"`、`MODE_GROUP_MEMBERS["draft"]=("draft","speed")`、`MODE_UI_ORDER` 插在 balanced 之后、`MODE_HINT` 与 `MODE_BASE_FALLBACK["speed"]="balanced"` 补齐。同族的意义：形状层里「加厚墙层 / 提高填充密度」的建议会被 `DRAFT_DROP_KEYS` 丢掉，不会一加上去就白提速。
- `time_budget_pct: 0`：速度优先档不允许比原工程更慢，时长回调只会减压不会减速度。
- 提速仍要过 8a~8d 硬约束，顶不破机型上限与耗材体积流量；不动任何温度。
- 实测（P2S/PLA/0.4）：均衡 层高 0.2、密度 15%、gyroid、外壁 170 → 速度优先 0.24 / 9% / grid / 208.3 → 快速草稿 0.24 / 15% / 200。
- 命令行：`python -m core.cli optimize x.3mf -m speed`（原 `--pref` 参数已删）。

**5. 打印板用 Studio 的中文名；耗材身份对齐；「保存 / 丢弃」讲清楚**

- 反馈原话：「这里打印板没有增稳低温打印板的选项」「选了我设置的耗材，导出后用切片软件打开，流量比例是默认的」。
- 板名（`core/thermal.py::PLATE_LABELS`）改成 Studio 菜单用词：增稳低温打印板 / 纹理PEI打印板 / 光面PEI（高温）打印板 / 工程材料打印板 / 低温打印板；`PLATE_ALIASES` 收 Studio 中文名、`Cool Plate SuperTack` 等写法，`normalize_plate()` 先判 supertack（否则 `Cool Plate SuperTack` 会被认成普通低温板，板温键就写错了）。
- 顺手修的真 bug：下拉只列 3 块板。`core/studio_env.py::_mo_plate_names()` 从翻译表里扫不到 `Supertack Plate`，`_norm_plate()` 又把 `Smooth PEI Plate / High Temp Plate` 与 `High Temp Plate` 归一成两个不同串，`supports_plate()` 于是把它们判成「本机不认识」被过滤掉。现在 `_canon_plate()/_plate_keys()` 按 `/` 拆开再用 `thermal.normalize_plate()` 比对，翻译表也补了 `SuperTack` 探测；实测 5 块板全部回来。`_ZH_PLATES["增稳低温打印板"]` 原来错映射到 `Cool Plate`，已改 `Supertack Plate`。
- 耗材身份对齐（`core/preset_diff.py::align_filament_identity`）：工程里只有通用值（`filament_flow_ratio == 1.0`、`filament_max_volumetric_speed == 0`、缺成本/喷嘴温度区间）而用户预设里有真值时，按预设补上并写回；用户自己调过的值不碰。实测 `flow 1.0 → 0.95`、`max_vol 0 → 18`、`filament_cost/nozzle_temperature_range_low|high` 缺失补齐，槽数与 `filament_settings_id` 一致。
- 新增 `core/preset_names.py::user_preset_values()`（把用户目录预设塞进 `bambu_profiles` 索引再沿 `inherits` 合并，实测「多彩屋petg」→ 114 个键）与 `compat_problem()`（复刻 Studio 的兼容过滤：用户预设看父预设的 `compatible_printers`）。
- 界面（`ui/main_window.py`）：①耗材列表里「Studio 在你当前机型上不会列出」的预设标记 ⚠ + tooltip 写原因，日志末尾汇总「不是预设丢了」；②新增 `_filament_dialog_hint()`，保存后直接说 Studio 弹「保存 / 丢弃」该点哪个（保存=用工程值覆盖预设、丢弃=改动不生效、想都保留就选「新建一份耗材」）。
- 关键验证：真件 3mf 经 `--export-settings` 回读，`filament_flow_ratio=['0.95','0.95','0.95']`、`filament_settings_id=['多彩屋petg']` 都在 —— **工程里的流量比 Studio 是认的**，用户看到「默认值」来自打开时的预设合并语义，不是我们没写进去。

**6. 保存后自检：这份工程的耗材页，Studio 打开会显示什么**

- 反馈原话：「我打开修改后的文件，没有显示我保存或者丢弃」「我用的就是 1.3 修改的」——说明不是 1.2 的老问题，而是**预设文件没找到**：Studio 认为没有差异可合并，于是既不弹窗，又按通用耗材显示默认流量比。
- 新增 `core/filament_check.py::diagnose(settings)`：只读判断三种情形并给人话结论 —— ①本机找不到这支预设（→ 会按通用料显示、不弹窗）②工程值与预设值不一致（→ 会弹「保存/丢弃」，并逐项列出差异）③一致（→ 正常显示）。
- 对比键：`filament_flow_ratio` / `filament_max_volumetric_speed` / `filament_type` / `nozzle_temperature` / `*_plate_temp` / `filament_cost`；数值按浮点比，其余按字符串忽略大小写。
- `core/preset_names.py` 新增 `preset_values(name, kind)`（系统预设也能解析）。`core/preset_diff.py::align_filament_identity` 增加一条判据：工程里的值若等于**基础预设**（`default_filament_profile`）的值，也算过期 → 用自己的预设值覆盖。这一条正是「工程里留着 Generic 的 0.98、预设是 0.93」的解法。
- UI：保存后日志直接打印自检结论（`ui/main_window.py::_filament_selfcheck`）。

**7. 修「选 P3C 却显示成 @BBL A1」**

- 根因：`print_settings_id` 是上一台机器留下的，机型没变 → `machine_sync.plan` 直接「机器页保持原样」，旧预设名原样写进输出；Studio 工艺页据此显示别家预设。
- `core/preset_names.py` 新增 `maker_code` / `preset_machine_code` / `rename_for_machine` / `machine_known`；`core/machine_sync.py` 新增 `_align_process_preset()`（同机型分支也会校验并纠正），换机型分支在 `remap` 失败时退化为「改后缀」并给 warning；本机没有该机器预设时额外警告「Studio 会退回列表第一台」。
- 测试：`tests/test_v12_features.py::TestForeignProcessPreset`（3 条）。

**8. 预设清单也扫用户目录**

- `core/preset_names.py`：`index()` 现在把 `%APPDATA%/BambuStudio/user/*/process|filament` 里的**用户预设**并进索引（同名以用户的为准，`compat` 为空时沿 `inherits` 继承父预设），`_stamp()` 也看用户目录 mtime（用户新装机型后缓存立刻失效）。
- 效果：用户自己加的机型/自己另存的工艺预设也能被匹配到，不再一律判成「本机没有」；`remap` 也能认出「多彩屋petg @BBL P2S」这种带机器后缀的写法对应的自建料。
- 测试：`tests/test_slice_compat.py` 的 strict 用例换成真正不存在的料名，另加 `test_user_preset_is_still_found_by_base_name`。

**测试**：主套件 `396 passed, 2 skipped, 224 subtests`，界面级 `35 passed`（合计 420；v1.2 是 387 + 24）。v1.3 新增 `tests/test_speed_mode.py`（9 条）+ `TestSpeedMode`（3 条），以及支撑三条：`test_user_disabled_support_is_never_turned_on`、`test_user_disabled_wins_even_when_geometry_wants_support`、`test_small_overhang_area_needs_no_support`。

## v1.2（2026-11-26）

**这一版新增三项「由你决定」的开关（都在识别面板第 3 行）：**

5. **耗材页怎么写**（`filament_write`）：三档 ——
   - *不改耗材页*：热床温度、风速、喷头温度、压力提前、流量比这些耗材页的键**一个都不写**，只调工艺；
   - *写进当前耗材*（默认）：在你自己那份耗材上改；
   - *新建一份耗材*：参数照写，并把 `filament_settings_id` 换成「原名 + 优化」——
     Studio 打开显示成一份改过但未保存的耗材，在耗材列表点「保存」就多出一份新的，**原预设不动**。
6. **熨烫**（`core/ironing.py`）：先选熨不熨、熨哪儿（跟随工程 / 只熨最顶面 / 熨所有朝上的面 /
   熨所有实心层顶面 / 不熨烫），再决定参数要不要自动优化。自动档按耗材 × 层高 × 喷嘴 × 优化模式算
   流量、间距、速度、图案；关掉自动就只改类型，四个参数保留你原来的值。
   规则库新增 `ironing` 节点（PLA 10%/0.15 mm/30 mm/s、PETG 12%/0.20/25、TPU 8%/0.22/20 等）。
7. **「其他」页的特殊模式**（`core/special.py` + `ui/special_dialog.py`）：逐件打印、螺旋花瓶、
   螺旋平滑、圆弧拟合、磨砂皮肤、避墙时也避支撑、顶面只打一圈墙、墙打印顺序 ——
   **默认全部「跟随工程」，只写你亲手勾的那几项**，软件不会替你开任何一项。
   CLI：`--ironing top --filament-mode new --special spiral_mode=1`。
8. **结论卡新增三行**：熨烫一句（类型 + 流量/间距/速度）、特殊模式一项一行、耗材页处理方式一句；
   行数超过 10 行时先牺牲「模型判定」，保证「要你看一眼」那句不被裁掉。

**修掉一个会让「新建一份耗材」直接保存失败的 bug（v1.2 补丁）**

- 现象：耗材页选「新建一份耗材」后点保存 → 弹「保存失败」，日志里是
  `TypeError: the JSON object must be str, bytes or bytearray, not list`。
- 根因：`filament_settings_id` 在工程文件里是**数组型键**（存成 `["Bambu PLA Basic @BBL P2S"]`
  这样的 JSON 文本），我们却把 Python list 直接塞进了 settings；写盘时
  `_typed_list()` 拿 list 去 `json.loads()` 就炸了。
- 修法：`filament_write.plan()` 改成 `json.dumps([name] * slots)` 按原形态写回；
  `threemf._typed_list()` 增加兜底（收到 list 直接返回，不再 json.loads）。
- 回归测试：`tests/test_choices.py::TestFilamentNewModeRoundTrip`（保存 → 重开 → 断言仍是数组）；
  另外跑了 3×5×2 = 30 种「耗材页 × 熨烫 × 自动」组合的保存矩阵，全部 0 失败。

**修掉三个「文件能存、但一到切片就报错」的 bug（v1.2 补丁）**

这三个都是拿真件丢进 Bambu Studio CLI 才暴露的：`save_as()` 成功、Studio 打开也不报错，
但一按切片就 `process not compatible with printer` / `Param values in 3mf/config error`，
一个 gcode 都不吐。

1. **换了机型就切不了片**：工程里有一句 `print_compatible_printers`（3mf 把工艺预设的
   「兼容机型」抄了一份进去）。只改 `printer_model` 不改它，Studio 仍按旧机型判不兼容。
   修法：换机型时把它写成**当前这一台**（`["Bambu Lab A1 0.4 nozzle"]`）——写整个兼容列表
   反而失败（实测）。
2. **只换喷嘴也切不了片**：同机型只改喷嘴时同样要改 `print_compatible_printers`；
   且 `0.20mm Standard` 这个工艺预设在新喷嘴上往往不存在，会挑一个「同机器 + 层高最接近」的
   （0.6 → `0.30mm Standard @BBL P2S 0.6 nozzle`）。新增 `core/preset_names.py` 扫本机预设清单
   做这件事（0.2 秒，结果缓存）。
3. **螺旋（花瓶）模式切不了片**：它在 Studio 里不是一个孤立开关，而是「单壁 + 无填充 +
   无顶面 + 无支撑」的一整套。只打开 `spiral_mode`，切片器直接报参数错误。
   修法：选螺旋就自动配套「墙层数 1 + 关支撑」（填充/顶面层由切片器按模式强制）。
   顺带一个安全修正：换耗材预设时**绝不跨材质**（找不到同名就把原名留着，不会把你的 PLA
   换成 ABS）。

**11 组功能切片矩阵（真件 = 鱼缸温度计支架，本机 Studio 02.03.00.70）**

| 组 | 写入 | 切片 | 一致 | 被改写 |
|---|---|---|---|---|
| 默认 | 44 | ✅ | 44 | 0 |
| 支撑·好拆 | 46 | ✅ | 46 | 0 |
| 支撑·极好拆 | 46 | ✅ | 46 | 0 |
| 喷嘴 0.6 | 55 | ✅ | 55 | 0 |
| 低温板 | 45 | ✅ | 45 | 0 |
| 工程板 | 45 | ✅ | 45 | 0 |
| 熨烫 top | 51 | ✅ | 51 | 0 |
| 特殊模式（螺旋 + 逐件） | 45 | ✅ | 45 | 0 |
| 冷天 + 新建耗材 | 46 | ✅ | 46 | 0 |
| 换机型 A1 | 44 | ✅ | 44 | 0 |
| 精细模式 | 59 | ✅ | 57 | 0 |

11/11 全部切出 gcode，**写入的键没有一项被切片器改写**。精细模式那 2 项
（`counterbore_hole_bridging`、`enable_order_independent_overlap_carving`）是切片器的内部开关，
本来就不写进 gcode 配置，现在界面上会标成「切片器内部开关（不进 gcode，正常）」而不是报错。

**切片器实测核对：参数不只是「写进文件」，而是真的进了 gcode。**

| 项 | 原工程 | 优化后（本机 Bambu Studio 02.03.00.70 实测） |
|---|---|---|
| 层高 / 墙数 | 0.2 / 2 | 0.23 / 3 |
| 外壁 / 内壁 / 首层速度 | 200 / 300 / 50 | 137 / 174 / 40 |
| 热床温度（gcode 里 M140 实际值） | 60 | 78 |
| 首层板温 | 60 | 83 |
| 风扇上下限（实际 PWM 峰值） | 40 / 80%（201） | 20 / 50%（127） |
| 支撑 | 关 | 开（183 条支撑路径） |
| 预计时间 | 1h 3m 43s | 1h 4m 7s（+0.6%） |

新增能力：

1. **「用本机 Studio 切片核对」按钮**（写入核对页签）与命令行 `python -m core.cli verify 文件.3mf`：
   调 `bambu-studio.exe --slice` 无界面切一片，从 gcode 里把层高、墙数、内外壁速度、首层速度、
   风扇上下限、热床温度、支撑开关读回来，逐项和表格对照；不一致的标红。
2. **支撑速度改成「只慢不快」**：原来 `support_speed` 按机型上限算，实测被抬到 206（原值 150）、
   接触面 142（原值 80）——树状支撑的细枝快了会晃、接触面快了更难拆。现在算出来比工程原值快就退回原值。
3. **板子列表只留 Studio 真有的五种**（原 1.2.4 内容）：「光滑 PEI」归进高温板，换机型按官方
   `not_support_bed_type` 过滤（H2C/H3C/P3C 没有低温板，A2L/X2D 也没有低温板）。

4. **「导入进去不对」的真根因：本机 Studio 根本没有那块板**（本机实测 Studio `02.03.00.02`
   的板型只有四个：`Cool Plate`、`Engineering Plate`、`Smooth PEI Plate / High Temp Plate`、
   `Textured PEI Plate`，整个 profiles 目录里 `Supertack` 出现 0 次）。工程与我们的输出都写着
   `curr_bed_type = Supertack Plate`，导入后 Studio 找不到这块板 → 板子退回默认、板温读的是它
   不读的 `supertack_plate_temp` 键。
   现在（`core/studio_env.py`）：读本机 Studio 的版本、认识的板型、机型清单，
   - 下拉只列**本机认识**且这台机器支持的板；
