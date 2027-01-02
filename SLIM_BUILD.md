# Spark Craft Launcher V1.11.5 构建说明

## 结论

V1.11.5 为当前正式发布，采用 Plan A 单文件（系统 Windows Media Foundation，不打包 FFmpeg 和内置字体）。
本版新增下载版本单击详情页与悬浮「另存为 / 更新日志 / 下载服务端」按钮，窗口支持自由调整长宽（最小 788×445），
社区资源文件直接保存到选择位置、折叠分组按需构建、Modrinth 多页并发加载、最快下载源测速与绿色下载进度，
并完成预加载/前端渲染优化和 PCL 主页侧栏展开时的右侧内容裁切修复。

| 产物 | 大小 | SHA256 |
|---|---:|---|
| V1.11.5 DLL16 正式 onefile | 27,491,473 字节 | `c93fc3d72f5713fb718aa93363a3417b0a36ba66d86a482e3481ff0bdfa33d0d` |
| V1.11.5 DLL16 正式 zip | 27,192,337 字节 | `8d7b9ffbe4016d7cf6cec990d6952703aa81536c14566b747f0860dc7cf849a4` |
| V1.11.5 DLL15 正式 onefile | 27,490,191 字节 | `33124d787c9b786dbc5a6cf70d9cf9c0cb698251e65a4cbf5992946e5ac95f96` |
| V1.11.5 DLL15 正式 zip | 27,190,949 字节 | `0cd1adf54ed2d52f2b86a6480bd49f7dce0841ed14febb76f31ec1589cd6ab2c` |
| V1.11.5 DLL14 正式 onefile | 27,217,521 字节 | `b80a75a4fbbc4299f6337fa498c361229b029b618a76e7d53b8bf22171d968ba` |
| V1.11.5 DLL14 正式 zip | 26,918,364 字节 | `3769a1aa1a3f8256774b10e5e6c1283d22b5903e33219624f1d4c2ab171eb4bd` |
| V1.11.5 DLL13 正式 onefile | 27,501,034 字节 | `1f911e98bdf0d7f337e3e94c9ad243fc00b7738e525fddc51c1ff76c37918258` |
| V1.11.5 DLL13 正式 zip | 27,199,525 字节 | `174440c044292f122f6c96bcac4e164642a6c3d353a1093597f246f773f4e548` |
| V1.11.5 DLL12 正式 onefile | 27,864,293 字节 | `9ba244c63260f3c0ec9c5ce3a561b673c4861b4535ba4cd1382a94830d1b15d2` |
| V1.11.5 DLL12 正式 zip | 27,562,853 字节 | `4b9726f2c3b679761a9b82e622a53decf84fe0602fd380c3b21d8ae2b992fa23` |
| V1.11.5 DLL11 正式 onefile | 27,862,252 字节 | `c62211b4dda5676cc5d23eb54045df79f10e895d7aea7a5278c785ec796cb318` |
| V1.11.5 DLL11 正式 zip | 27,560,849 字节 | `076e608e80d561900455d8ddb7928524d419b4b112025a1fe9c884643c128065` |
| V1.11.5 DLL10 正式 onefile | 27,851,802 字节 | `8638819e02f5240dbfde58499b4ed872c23dada1ce54030b76457c04a5eb79b3` |
| V1.11.5 DLL10 正式 zip | 27,550,739 字节 | `29b5e94a448fb8b9bed0b9af565f97162edaf592ecdd2e89e7bcc386e5cf663f` |
| V1.11.5 DLL9 正式 onefile | 27,848,950 字节 | `c6a984391652e9a76eb5f3aa521c798228f01f645c2bdc0ef4f0ba98dcc107a9` |
| V1.11.5 DLL9 正式 zip | 27,548,014 字节 | `61023c590ca6103580fa4ae525322670a5820875528580ab316bf262680248b2` |
| V1.11.5 DLL8 正式 onefile | 27,847,347 字节 | `50cc52b8d1c0fbc175e8613619371d78e4e3d28a0208efeb6b5a69e85d018874` |
| V1.11.5 DLL8 正式 zip | 27,546,114 字节 | `b48a306562246a48dd59067a16681e79f0b8d703d1d0539ceb72131fa1b4dee0` |
| V1.11.5 DLL7 正式 onefile | 27,845,753 字节 | `712db9afb7b99f4a28cfa831320c1bde4d5c691644c3c843fe133bb3c6986050` |
| V1.11.5 DLL7 正式 zip | 27,544,505 字节 | `6efc7648ef2dc057e0a9b66c32185d0b2f2cd4f746c46b8524668216242181be` |
| V1.11.5 DLL6 正式 onefile | 27,830,222 字节 | `eb3d1b852c4dffb76370753351f3891889b8cc4a1d00e450880f0ba9f64d1ec1` |
| V1.11.5 DLL6 正式 zip | 27,528,877 字节 | `03784f98a70217919fbab56df330e3ede73dbeed3ce388226eef18a537e0ee38` |
| V1.11.5 DLL5 正式 onefile | 27,799,179 字节 | `f5e1aebd17a367ca0c70f1f18f9b913e320bed23ef8faead518ae23117049c54` |
| V1.11.5 DLL5 正式 zip | 27,497,959 字节 | `3ff233dd9153716924a3a31366d31c5cdcba57ccb359bc8f290b3ff1bc66f23b` |
| V1.11.5 DLL4 正式 onefile | 27,788,165 字节 | `7e71726d49a7197342d5417aee31a48a5a066705126e29df288c97924de7cfee` |
| V1.11.5 DLL4 正式 zip | 27,486,810 字节 | `0780e792d4d78b9495dbb67e97332c1c389f54eb24e8c4de1616bc7d845952b8` |
| V1.11.5 DLL3 正式 onefile | 27,779,201 字节 | `1ea1acff941bdb3607ba3964f1351f12cd2524398d23d23b3c0d86068b54de05` |
| V1.11.5 DLL3 正式 zip | 27,477,844 字节 | `dd0bd97964e0939fea2f0fe6ce5d7d475b15a295e9726fb4dda21875cba60e8f` |
| V1.11.5 DLL2 正式 onefile | 27,777,531 字节 | `0580898eaedeb3c362beef0cc53f6c9fff472d2c141a0bac40a2d93be90ed7b0` |
| V1.11.5 DLL2 正式 zip | 27,475,915 字节 | `b71b80c317d4b15969740274572ad4d02f3352af968d547289e2d1e9930b65b6` |
| V1.11.5 DLL1 正式 onefile | 27,777,379 字节 | `c69c2edbbc58db77e2511cabeed986ca3a1faba40b058b6285de9680af9f954f` |
| V1.11.5 DLL1 正式 zip | 27,475,845 字节 | `fdd330e1463c93132913662755bb606b57ebfe4fdeef781baccf5ccd24f74bce` |
| DLL58 正式 onefile | 27,754,549 字节 | `60ffbcaa05e961dcc131aa65dd8e2495b3065f1d0e3d9aad4e2b830db9cc7602` |
| DLL58 正式 zip | 27,453,662 字节 | `22b4e2cb6f729ef04c3a8c2f04a463637233bbc977687c0434ec8e2197c0a529` |
| DLL57 正式 onefile | 27,753,961 字节 | `8a46d630ccd7567bb005ddd7c9b05e76058ac151b6a0e7b303ba2dcba3b4aa57` |
| DLL57 正式 zip | 27,453,138 字节 | `ffe5d2658da352fd5713701b53951ce72c7901246f20756fd83720f5ffc0d41d` |
| DLL56 Plan A onefile | 27,752,302 字节 | `e197769b62df07797c1aac0cedb99bf138c6366dc8c7dc6c3b2bb55d9c4a718f` |
| DLL56 Plan A zip | 27,451,469 字节 | `d3d15d982193d970445a162715ee950af0dfdf42aaa0ce5f51b82378bdeb0589` |
| DLL55 Plan A onefile | 27,740,952 字节 | `5380ce23d1e1e89758f24b90e4fc353268a15f32e77040ed1dac3ba1d85db37c` |
| DLL55 Plan A zip | 27,440,046 字节 | `a51cb6495fe9105e07d9e01a2f96fd45cee40ed92b41b3cfffb6f185672d33ba` |
| DLL54 正式 onefile | 37,695,870 字节 | `6ca50d7818897af07ce212ef65bfb55b7d0b64f85083ee0922dfab9d0837b10a` |
| DLL54 正式 zip | 37,381,402 字节 | `1ba5125763de83af60d6fa8d1930abd3c7126b6ad479acc9fd8fb65f1ffa7009` |
| DLL53 正式 onefile | 39,010,885 字节 | `895704191b971b35927c4d75d77619d13f9089e1289247a9e76b380341b02964` |
| DLL53 正式 zip | 38,696,087 字节 | `453922473e13248137bc296134a409b7eac7fb4bb5600f494f96a1572fac48f0` |
| DLL52 正式 onefile | 30,032,484 字节 | `e2d5d83e9565f6456ae684578ab9704f17c5cdbd31469e64729eb4fe0236ea27` |
| DLL52 正式 zip | 29,734,806 字节 | `ccb9359c7889985aafdbf8820bf13ea201a2c7c7ee76cd830ad10b455646294d` |
| DLL51 onefile（历史基线） | 30,032,031 字节 | `e23091d645516b70639adb287570e6aef098ffaab6606f858af2fde08d957976` |
| DLL51 zip（历史基线） | 29,734,514 字节 | `91f92a52f2fc265580120bbd784b04193979a7b380b1937a4e5c39360c280871` |
| DLL48 onefile（历史基线） | 30,028,656 字节 | `8f586f430e343423349b581961116d971f6086a001f669bcd0527074bf13a091` |
| DLL48 zip（历史基线） | 29,731,285 字节 | `5069560adcf8958ef63e3745162c5b6e5ee6f19241c72d64569a9b15c9ee43bd` |
| DLL47 onefile（历史基线） | 30,018,886 字节 | `6bb6613b085a32ae7d1203bd04da673ed2ff2404c4f9ff1d871d714cd821e659` |
| DLL47 zip（历史基线） | 29,721,103 字节 | `f1057ff2aeb14dbfa9beb7505019b47832e56ee825b8c9493d548c00d4097b2e` |
| DLL46 onefile（历史基线） | 30,016,589 字节 | `1e17b827d12cd85c2099b541145442d5c85029b6239b0c1d5c0c4eb3f5bb5fc9` |
| DLL46 zip（历史基线） | 29,718,842 字节 | `c20f6d57e7a2fc03228bc6f70043960fe06a2352ca9940eecf69270a07209adc` |
| DLL45 onefile（历史基线） | 29,953,652 字节 | `22ad19940327c974be6bdfc46b826a0234fe2603ef159f77c569fb64d5e08bb1` |
| DLL45 zip（历史基线） | 29,655,714 字节 | `86d3af445057b128594900615a28445768fd5a88d150271c1ee42a9b47e00b27` |
| DLL44 onefile（历史基线） | 29,926,348 字节 | `f91f8787ce5c9f0d30fa5db2b564f04b535ecf63f1e02f393b20bbd747c7a48a` |
| DLL44 zip（历史基线） | 29,628,578 字节 | `f92bffbc904d0bb8daa17f5ccd3d322e2ba7563e674d0439bb053ab0c41582d1` |
| DLL43 onefile（历史基线） | 29,914,606 字节 | `34be026ce67cace7f7b581552b780565f54f9099503ad57430fea84c4d7c2fea` |
| DLL42 onefile（历史基线） | 29,906,369 字节 | `3b17c87469c330e52bd2c14b470d12c156c8bee78e820ccc41e7472c1529438d` |
| DLL41 onefile（历史基线） | 29,903,516 字节 | `89eed52c2d55dfe9ee33a921e155008ec251ec059935d7651b789f4abdc8c39a` |
| DLL40 onefile（历史基线） | 29,882,773 字节 | `89c75da5a249e5a34d31e18fb1f46630a8bd9a3097b67fff7fa13ed3188895e8` |
| DLL39 onefile（历史基线） | 36,662,822 字节 | `289383100f2209b5d2105e1aa25d5f5e76c80ac5a0e24cf4bc2d66379f73455c` |

- 构建号：`SCLREL1.11.5.R20261219.RP1.DLL16`
- DLL16 修复：修复侧边栏展开后文字全部不可见——`SideNavDelegate` 文字绘制不再乘以初始为 0 的旧 `_text_opacity` 属性，改用内容淡入透明度并在状态复位时同步归 1；保留展开/收起 150ms 淡出淡入。正式 exe 27,491,473 字节、zip 27,192,337 字节；提供 DLL15/14/13/12→DLL16 四个增量补丁。
- 构建号（历史）：`SCLREL1.11.5.R20261219.RP1.DLL15`
- DLL15 起：披风译名按英文名直接匹配中文（不再依赖 UUID/id），翻译文件改为平铺英文名映射；刷新披风状态为“正在刷新... / 刷新成功！ / 失败！原因：xxx”，切换披风状态为“正在切换披风... / 切换成功！ / 切换失败！原因：xxx”，切换中再次点击提示“当前正在切换披风...”；披风译名仅在启动后后台下载一次，更新启动器下载期间暂停、取消或失败后恢复，刷新/切换只读本地缓存；所有 QTabWidget/QTabBar 页签加入栏位交叉淡入与页面淡入过渡，PillTabButton 选中色 160ms 过渡；侧边栏收起/展开文本与图标 150ms 淡出淡入，侧栏覆盖层固定右侧间距不再逐帧重排页面；主题分片应用改为 12ms/4ms 预算并跳过重复队列，加载遮罩完成后卡片淡出，缓解页面加载与侧栏操作瞬时卡顿；重新内置 qwebp.dll 修复 Mod 图标，改用 ctypes MessageBeep 去掉 winsound 控制体积；正式 exe 27,490,191 字节（≤27,501,034 基线）、zip 27,190,949 字节，DLL14/13/12→DLL15 三个增量补丁位于 Release。
- 构建号（历史）：`SCLREL1.11.5.R20261219.RP1.DLL14`
- DLL14 起：V2 热更/冷更加载器 `core/hotload.py`（纯标准库 + 硬编码 Ed25519 manifest 公钥，白名单 Finder 只处理 L2 `SCL/hotfix` 与 L1 `SCL/modules`，失败静默回落 exe 内置）；API `install/dispatch/wire/build/replace_widget/rebuild_ui/safe_mode`；页面注册表 `PAGES` 覆盖 13 个页面，`PageHost` 异常回退与 `ErrorCard`，主窗口失败显示最小安全界面；QSS/中文文案/图标外置到 `SCL/theme`、`SCL/i18n`、`SCL/assets`，默认资源包首启动离线释放，原版 `Loading_small.gif` 继续作为加载图标（缺失时程序化旋转动画降级）；`scl_patcher.py` 新增 `build-hotfix`/`build-modules`/`verify`（Ed25519 签名、fingerprint、哈希/版本闸/体积门禁）；`update.json` 三通道 hotfix > modules > kernel patch > full，下载落地 `SCL/state/pending` 下次启动应用，支持 `boot_ok`/`crash_count`/`reject.list`/`backup` 回滚与安全模式；任务栏原生样式位 `WS_MINIMIZEBOX|WS_MAXIMIZEBOX|WS_SYSMENU`、`SC_RESTORE`、条件 `raise_/activateWindow`；正式 exe 27,217,521 字节（较基线 DLL13 净减 283,513 字节），新增 `core/hotload.pyc` 门禁 ≤8 KB、modules zip ≤600 KB、hotfix zip ≤100 KB。
- 构建号（历史）：`SCLREL1.11.5.R20261219.RP1.DLL13`
- DLL13 起：P0 缺陷修复（版本扫描单目录 OSError 跳过与版本目录不可读提示、jar 元数据 8MB 上限、配置保存失败一次性 toast）；P1 路线 A exe 增量补丁（`core/patch.py` 纯标准库 SCLPEXE1 + `scl_patcher.py` 发布工具，`update.json` 取 Release 附件并回退固定路径，`UpdateDownloadWorker` 优先下载补丁并校验 old/new sha256，失败静默回落全量，产出 `SCL/update/Spark Craft Launcher.exe.new` 复用现有替换流程）；P3 缺陷修复（文件名过滤/保留名/UTF-8 200 字节截断、Modrinth `game_versions`/`loaders` 过滤、网络错误中文摘要、版本列表省略标签、QPainter save/restore 体检、Java 1.21.12/1.22 档位、重命名 UTF-8 长度限制）。P2 保留现有视频/音乐所需的 QtMultimedia 与图片格式插件，仅剔除未使用的 update_dialog 隐藏导入与 sparkler.ico 资源。
- DLL12 起：`resolve_current_account` 增加 `allow_offline_fallback`，账号页已显示时侧边栏刷新不再把正在切换但尚无账号的第三方/正版登录模式改回离线，修复点击第三方登录立即跳回离线的严重问题；账号页登录模式切换改用自绘 `PillTabButton` 胶囊圆角按钮，修复 Win10 下选中态变矩形；启动时清理 `_PYI_*` / `_MEIPASS*` / `PYINSTALLER_*` 环境变量，`restart_launcher` 使用清理后的子进程环境，避免新启动的 PyInstaller onefile 实例复用即将删除的旧 `_MEI` 临时目录而报 “Failed to start embedded python interpreter!” / “Failed to remove temporary directory”。
- DLL11 起：关于页“检查更新”在有新版本时切换为“立即更新”，点击后启动器更新下载纳入 `DownloadManager` 任务（下载管理与任务栏绿色进度条同步、按钮显示“下载中 X%”）；下载完成后不强制退出，提示“新版本下载完成！点击重启。”，点击按钮或提示重启更新，未点击则保留 `downloaded_update.json` 由下次启动自动替换。关于页新增“更新日志”按钮，用独立 `UpdateLogDialog` 显示 Release 更新说明。侧边栏通过 `core/account_state.py` 统一解析当前账号，修复空账号配置时偶发显示未登录/第三方登录。标题栏拖动在帧间隔到期时立即移动降低一帧延迟；Win+D/系统隐藏及任务管理器 WM_CLOSE/SC_MINIMIZE 走最小化/关闭动画。新增 `core/transfer_stats.py` 平滑速度跟踪器，修复 `moved >= 0` 重复回调把速度覆盖成 0 B/s 的问题，下载管理未知速度显示“—”，版本安装通过 RepairEngine 回传字节统计显示真实速度。
- DLL10 起：缺少 `PySide6.QtMultimedia` 时 `BackgroundMusicPlayer` 降级为不可用状态（所有控制接口安全空操作，`has_tracks()` 返回 False 隐藏音乐按钮），设置页“个性化”标签对背景/音乐加载分别捕获异常并在音乐不可用时禁用控件、提示“当前版本不支持播放背景音乐”；新闻页在 Qt Network 报 `TLS initialization failed`/SSL/证书握手失败时自动通过后台线程调用 Python `HttpClient` 回退获取新闻正文。
- DLL9 起：启动时将 Windows 系统 ROOT 根证书与 certifi 合并为本地 `SCL/cache/ca_bundle.pem`，通过 `REQUESTS_CA_BUNDLE` / `CURL_CA_BUNDLE` / `SSL_CERT_FILE` 与 `HttpClient` 统一用于 requests/urllib，修复系统代理/校园网环境误报证书校验失败且不关闭证书校验；Minecraft 授权接口遇到证书/TLS/网络异常时短暂退避重试 3 次，刷新失败记录原始日志。
- DLL8 起：每次刷新披风都绕过 HTTP/CDN 缓存重新下载 GitHub 翻译文件（带唯一时间戳与 no-cache 请求头），成功后原子覆盖本地 `SCL/cache/cape_translations.json`；下载/解析失败使用上一次成功缓存，无缓存时才回退 MC 英文原名；披风刷新与切换错误统一经 `friendly_auth_error` 转成友好中文（HTTPS 证书校验失败、网络不稳定等），不再向用户显示 HTTPSConnectionPool/SSLError 原始报错。
- DLL7 起：披风译名改为从 GitHub `data/cape_translations.json` 动态获取，获取失败或缺少条目时回退 Minecraft 原英文 alias；刷新披风列表只更新缓存并显示“正在刷新 / 刷新成功 / 刷新失败原因”，修改披风直接使用缓存列表；修复启动后首次点击账户被延迟默认导航覆盖、披风刷新后清理 Worker 引用导致的滚动卡顿/无日志崩溃；重复启动不再弹出已在运行提示，改为恢复并置顶已有窗口并播放 Windows 系统提示音；重写全局平滑滚轮并修复动画对象累积；本地主页文件改到 `SCL/Custom.xaml`，不再创建 PCL 文件夹并忽略旧 PCL/Custom.xaml。
- DLL6 起：修复 PCL 预设卡片与长文本间距、折叠文本与 CanSwap 收起动画结束后底部留白、换行文本高度计算和回声洞刷新后留白，回声洞右上角刷新仅更换正文；修复预设主页/远程主页强制刷新、缓存旧警告清理与预设列表精简（移除“你知道吗”）；修复点击最小化/关闭与从任务栏恢复时的闪屏，新增 Windows 风格关闭窗口动画；背景视频/雪花/烟花/加载动画按全部显示器最高刷新率实时同步，视频按源帧率播放且拖动不暂停；节日雪花在立冬、平安夜/圣诞节、跨年 12 月 31 日 18:00 至 1 月 1 日 06:00、春节假期全天开放，烟花在跨年时段与除夕/正月初一全天开放，新增圣诞树/礼盒/彩灯与春节灯笼/梅花/红包等节日装饰、节日彩蛋右键菜单，切后台暂停生成新粒子并让已存在粒子播放完。
- DLL5 起：PCL 所有预设及自定义页面统一为透明页面底 + 半透明圆角卡片，适配深浅主题并在主题切换时保留滚动位置；Custom.xaml 补齐 MyCard/容器 Background（含 #AARRGGBB 半透明）、ImageBrush/模糊背景、SVG Path 与按钮/列表 SVG Logo、删除线/字体族/行内代码、切换页面/启动游戏事件、变量与设置同步；`CanSwap` 卡片改用与新闻页一致的旋转箭头及 190ms 高度动画；按钮改为低对比半透明层次（普通/高亮/危险/文字链接）；修复缓存警告重复前缀与原始 urllib3 异常、刷新时残留旧警告和“刷新中”按钮；主页图片按可见性懒加载、隐藏页面/标签页不再预载大图，渲染事件泵按时间节流并清空旧页面降低加载卡顿；最小化/恢复先绘制覆盖层再切换避免闪屏；雪花烟花恢复节日时间控制，进入新周期默认开启且保留当前周期内手动关闭状态。
- DLL4 起：新增窗口最小化与任务栏恢复动画；解码组件下载进度条改为自绘圆角胶囊；安装完成显示“重启”并支持一键重启，重启后显示“重新下载”，匹配下载源时进度条为不确定动画并显示“正在寻找高速下载路线...”；下载组件时显式注入 `QT_PLUGIN_PATH`/`PATH` 并写入 `QCoreApplication` 插件搜索路径，诊断日志枚举实际已加载插件；组件清单优先最新 Release 并保留旧版兜底，压缩包增加 latest 候选；修复特殊周快照后缀分类，支持重新下载替换被当前进程占用的组件。
- DLL3 起：选择 Mod 文件版本与加载器版本后自动折叠对应列表；修复从版本详情页下载后移除详情页导致底层页面切回主页、关闭下载管理后页面与侧边栏“下载”选中不一致的问题；下载解码组件期间按钮显示“下载中...”，失败后恢复原按钮文本。
- DLL2 起：修复下载可选解码组件时面板/进度条错位；修复切换主题后下载页版本列表不重绘；Forge/NeoForge 离线安装不再改写处理器链并提前预取 Mojang 映射；主页与版本/加载器选择列表按内容自适应高度；激活 FFmpeg 解码组件后强制使用 FFmpeg 后端并校验完整编解码库，清理失败缓存，修复 Si.mp4 识别与解码。
- V1.11.5 起：版本列表单击进入详情页，悬浮显示另存为/更新日志/下载服务端；另存为创建版本文件夹保存 JSON+JAR，服务端下载进入下载管理；窗口自由缩放（最小 788×445）；Mod 文件直接选择保存位置、折叠分组延迟构建、Modrinth 多页并发加载、最快下载源测速与绿色进度；启动预加载/前端渲染优化；修复 PCL 主页长简介固定宽度导致侧栏展开后右侧内容被裁切。
- DLL58 起：可选解码组件默认使用 GitHub Release 加速线路，并并发测速选择最快的清单源；设置页支持主题适配提示。
- DLL57 起：登录凭证迁移到 C 盘 `%LOCALAPPDATA%\SparkCraftLauncher\credentials.json`，清理旧配置备份；Windows 11 隐藏组件入口；修复未发布版本提示的深色主题配色。
- DLL56 起：新增可选 FFmpeg 解码组件面板，用户点击后才下载；组件有效时在导入 Qt 前注入插件和 DLL 目录，不设置 `QT_MEDIA_BACKEND`，失效自动回退 WMF；Mod 文件列表识别 `25w46a` 等周快照版本，未知版本不再错误归入“未知版本”。
- DLL55 起：Plan A 精简构建，移除随包 FFmpeg 与内置字体，媒体改走系统 WMF；Mod 文件列表按 `(Minecraft 版本, 加载器组合)` 分组，支持 Fabric / Forge / NeoForge / Quilt / LiteLoader / Rift / OptiFine 图标和标题；同一文件的多加载器归入组合板块；rc/beta/pre/snapshot 统一排在同基础版本正式版之后。
- DLL54 起：修复背景视频失败缓存跨解码器/版本仍生效的问题（Si.mp4 在 Win10 使用 FFmpeg 重试）；精简 Black 字重子集，包体减少约 1.3 MB。
- DLL53 起：PCL 主页四模式、预设/本地/联网 XAML 安全渲染、Viewbox 缩放、MyCard 叠层、图片占位、下载事件、刷新/切页加载遮罩；Windows 10 使用随包 FFmpeg 后端，Windows 11 使用 WMF。
- DLL52 起：新闻图片按请求时的新闻签名写入缓存，旧回包不再污染新缓存；手动刷新强制重拉图片；刷新按钮 5 秒冷却。
- DLL51 起：版本详情加载器版本列表字体提升到 12pt、图标 18px、行高 32px，解决展开后版本号过小。
- DLL50 起：无法播放的背景视频会持久记录并跳过，自动切换下一个背景；仅播放 `mp4/m4v/mov/wmv/avi`；修复下载完成后的重复更新器启动和回执写错目录导致的误报。
- DLL49 起：版本详情加载器卡片整行可点击展开/收起；状态文字“可以添加”、已选版本、标题和空白区域均响应，失败/超时文字仍执行重试。
- DLL48 起：下载页版本列表改为虚拟化平铺列表，只绘制可见行；两行展示版本号与日期/最新标签/愚人节文案；移除折叠卡和版本数量；新增在线文案 seed/cache/远端刷新。
- DLL47 起：打包版版本列表在官方/Piston/BMCL 全部超时后回退 Modrinth 标签源，生成完整版本清单并写入缓存。
- DLL46 起：版本类别下拉改为自绘 Tool 弹层，杜绝自动收起；社区资源筛选统一为自绘下拉并移除“全部加载器”；Forge/NeoForge 增加 CurseForge/GitCode/本地安装器兜底，OptiFine 缩短探测并隐藏无版本项。
- DLL45 起：背景视频 WMF 后端与黑帧/解码失败诊断、26.3 多源元数据和逐源日志、
  版本源真正切换、Mod 递归/JiJ 统计、现有实例整合包备份合并、新闻 Archive、
  统一错误/重试状态、下拉和右键菜单圆角。
- DLL44 起：`.old` 每轮删前清进程、任务栏更新器父进程路径校验、背景黑帧回退、
  快照版本精确匹配、整合包现有实例安装、必需/可选依赖分组。
- DLL43 起：启动/点击性能优化、原生 Windows 任务栏进度、关闭媒体释放、启动修复单次链路、
  Capsule 版本筛选、圆角返回按钮、版本列表标签/行高/省略与文件选择状态色。
- DLL42 起：整数内存参数、PCL 风格启动脚本、BMCL/OpenBMC 安装器回退、
  installing/updated/failed 更新回执、空暂存文件默认拒绝、多哈希全量校验。
- DLL41 起：镜像优先数据源、分页回退、staged 安装/Java 回滚、版本重命名日志、
  单实例窗口唤醒、Mod 同名备份、更新源测速与 SHA512 校验、打包版可靠退出。
- DLL40 起：WMF 媒体后端、无 Tcl/Tk 闪屏、浅/深/中性三套图标、窗口四角填充式 1px 边框、
  启动不再整窗透明渐显；雪花/烟花最高 120 FPS，加载动画最高 60 FPS。
- 构建入口：`python build_plan_a.py`（当前正式发布，Plan A）；`python build_slim.py` / `python build_onedir.py` 仅保留内部/回滚构建
- 安装包默认目录：`%LOCALAPPDATA%\Programs\SparkCraftLauncher`
- 不使用 UPX，不删除静态图片解码插件。

## DLL16 更新

- 修复侧边栏展开/收起后导航文字全部消失：`SideNavDelegate.paint` 的文字透明度不再乘以未初始化的 `_text_opacity`（原初始为 0），统一使用内容淡入透明度；`set_collapsed`/动画结束/恢复默认时同步重置透明度为 1.0。
- 保留侧栏文字与图标 150ms 淡出/淡入效果；新增回归测试确保展开后文字透明度为 1.0。
- 体积：exe 27,491,473 字节、zip 27,192,337 字节；提供 DLL15/14/13/12→DLL16 补丁；`update.json` 目标 DLL16，旧内核直接走内核补丁。
- 冷更新 m4（`modules-1.11.5-m4.zip`，min_kernel/max_kernel DLL16，5,745 字节）：侧栏收起/展开时仅导航文本淡出/淡入，左侧图标保持常亮不参与透明度动画；不更换内核 exe。
- 冷更新 m5（`modules-1.11.5-m5.zip`，min_kernel/max_kernel DLL16，累计包含 `core.memory`、`ui.widgets.side_nav` 与 `ui.pages.settings_page`）：设置页首次构建改为事件循环分片调度（每步让出事件循环，按耗时 2–12ms 间隔继续），侧栏收起定时器/收展动画/拖拽窗口期间暂停构建，消除首次打开设置时侧栏动画与背景视频的严重卡顿；保留 m4 侧栏图标常亮修复；`core.memory` 在 Windows 优先用 kernel32 查询内存，`SettingsPage` 不再同步导入 psutil（省去首次约 15ms 阻塞）。
- 冷更新 m6（`modules-1.11.5-m6.zip`，min_kernel/max_kernel DLL16，累计包含 `core.memory`、`ui.widgets.side_nav`、`ui.pages.settings_page`、`ui.pages.mod_browser_page`）：修复 `ProjectFilesDialog` 构造时 `转到 MC 百科` 按钮未挂父级就 `setVisible(True)` 导致顶层白色小窗闪现；Mod 版本列表新增顶部大版本筛选条（全部/26.4/1.21/…/远古版），`26.4-snapshot-6`、`26.4-beta` 等测试版/快照归入对应大版本分组不再单独分类，保留加载器+版本折叠行并按大版本筛选。
- 冷更新 m7（`modules-1.11.5-m7.zip`，min_kernel/max_kernel DLL16，累计包含 `core.memory`、`ui.widgets.side_nav`、`ui.pages.settings_page`、`ui.pages.mod_browser_page`、`ui.pages.mod_manager_dialog`）：游戏设置 Mod 管理列表改为事件循环分片填充（首屏仅同步第一行，其余每批最多 6 行/6ms 逐帧追加），并缓存每行 48px 图标避免重复绘制；搜索/筛选/刷新会取消未完成批次，400 个 Mod 首屏同步返回约 2ms、单批最长约 7ms，消除加载时启动器卡顿。
- 冷更新 m8（`modules-1.11.5-m8.zip`，min_kernel/max_kernel DLL16，累计包含前述模块及 `core.version_icon`、`core.modpack`、`ui.pages.home_page`、`ui.pages.version_page`、`ui.pages.game_settings_page`、`ui.pages.loader_modify_page`）：新增统一图标解析 `core.version_icon`，自己导入的整合包存在整合包图标时优先显示整合包图标（即使配置里遗留/默认了加载器图标），仅在无整合包图标时回退对应加载器图标；扩展图标提取候选（嵌套 `.minecraft/`、`minecraft/`、`overrides/`、`client-overrides/`、`PCL/`、`icons/`、更多文件名及 `iconKey`、`icon.ico`），导入后记录已有图标；游戏设置“图标”下拉新增整合包图标选项并作为导入整合包默认项。

## DLL15 更新

- 披风翻译：`core/cape_translations.py` 改为英文披风名直接匹配中文名，不再用 UUID/id 确认；`data/cape_translations.json` 转为平铺英文名→中文名映射并保留 schema/updated 元数据；Minecraft 返回列表无译名时回退英文原名。
- 披风状态与刷新：刷新只读本地缓存与缓存披风列表，状态依次显示“正在刷新...”“刷新成功！”“失败！原因：xxx”；切换显示“正在切换披风...”“切换成功！”“切换失败！原因：xxx”，切换进行中重复点击提示“当前正在切换披风...”；切换成功同步本地缓存状态。
- 启动期翻译下载：`start_startup_cape_translation_download()` 保证每次启动只下载一次；`main.py` 启动后延迟触发，`CheckUpdateWorker` 兜底触发；`UpdateDownloadWorker` 在更新下载期间暂停翻译下载，取消/失败/异常退出后恢复；刷新与切换不再联网下载翻译。
- TAB 动画：新增 `ui/widgets/tab_animation.py`，通过全局事件过滤器为所有 QTabWidget/QTabBar 挂载页签栏交叉淡入与页面淡入；`PillTabButton` 选中背景/文字颜色 160ms 过渡；兼容页面自带 TAB 淡入逻辑不重复叠加。
- 侧栏与流畅度：`SideNavDelegate` 增加内容透明度属性，收起/展开 150ms 先淡出旧状态再切换淡入新状态；侧栏展开保持右侧内容间距不变（覆盖层），避免整页 reflow；`MainWindow` 展开版本号三层文本淡入；`ThemeManager` 分片改为 12ms 间隔 + 4ms 预算并跳过重复队列；`LoadingOverlay.finish()` 进度完成后卡片淡出再隐藏。
- 体积与兼容：恢复内置 `qwebp.dll`，`winsound` 改用 `ctypes.windll.user32.MessageBeep` 后剔除；exe 27,490,191 字节、zip 27,190,949 字节；`update.json` 目标 DLL15，提供 DLL14/13/12→DLL15 补丁，清空 modules/hotfix 下载地址确保旧内核直接走内核补丁；既有 m3 模块包仍兼容 DLL15。

## DLL14 更新

- 热更/冷更：新增 `core/hotload.py`（入口）与 `core/_hotload_impl.py`（标准库实现），manifest 使用 Ed25519 验签；`SCL/modules` 外部模块与 `SCL/hotfix` 函数补丁均校验白名单、SHA256、版本闸、fingerprint；外部加载失败静默回落内置并写入 `SCL/state/reject.list`；`main.py` 首行调用 `hotload.install()`。
- 资源外置：`SCL/theme/app.qss`、`SCL/i18n/zh_CN.json`、`SCL/assets/`（含原版 `Loading_small.gif` 与 PCL 素材）由 `data/default_resources.zip` 首启动释放；QSS 坏文件回落默认样式；删掉 SCL 可自动恢复默认资源。
- 页面与调用点：13 个页面注册到 `PAGES`，主窗口通过 `PageHost`/`hotload.build` 构建并统一用 `hotload.wire` 连接信号；`core.launch`/`core.version`/`core.net`/`core.update`/`core.mods` 的关键调用改为运行时模块属性查找。
- 发布端与客户端：`scl_patcher.py` 支持 `build-hotfix`/`build-modules`/`verify`；`update.json` 升级 schema 2 三通道（hotfix > modules > kernel patch > full），待应用包写 `SCL/state/pending`；支持 `boot_ok`、`crash_count`、`backup`、`reject.list`、安全模式与三层版本显示（如 `DLL14.h1.c1`）；崩溃日志记录 kernel/modules/hotfix、异常类型、最后 15 帧与触发页。
- 任务栏修复：无边框窗口补充 `WS_MINIMIZEBOX|WS_MAXIMIZEBOX|WS_SYSMENU` 原生样式位，`nativeEvent` 增加 `SC_RESTORE`，`showEvent` 仅在首次显示或从最小化恢复时置前。
- 体积：exe 27,217,521 字节、zip 26,918,364 字节；DLL13→DLL14 补丁与 DLL12→DLL14 补丁位于 Release；`hotload.pyc` 717 字节（≤8 KB）。
- 冷更新 m1（`modules-1.11.5-m1.zip`，min_kernel DLL14）：Mod 前置自动展示、无匹配版本保留所有文件、图标磁盘缓存并发拉取、Mod 下载进度节流、版本类型归一化与下载管理 ETA 标题修复；不更换内核 exe。
- 冷更新 m2（`modules-1.11.5-m2.zip`）：文件列表拉取全部版本，匹配当前版本分组展开、不匹配版本折叠显示；冷更新包内附带 `qwebp.dll` 并在运行时注册 Qt 图片插件，修复精简内核缺少 WebP 解码导致多数 Modrinth 图标不显示；不更换内核 exe。
- 冷更新 m3（`modules-1.11.5-m3.zip`）：检测到新版本提示统一为“检测到新版本，点击立即开始下载安装更新！”，手动/自动提示均可点击直接开始下载安装；合并 m1/m2 修复。

## DLL13 更新

- P0 缺陷：`VersionManager._scan_versions` 对单版本目录 `PermissionError` 精确跳过并记录 `last_versions_error`，版本目录整体不可读时首页/版本页显示「版本目录无法读取，请检查权限」；`mod_scan` 与 `modpack` 共用 `MAX_METADATA_JSON_BYTES = 8MB`，跳过超大 `fabric.mod.json`/`toml`/`mcmod.info`；设置页、版本页、收藏/昵称、账户页等配置写操作检查 `save()` 返回值，失败时同会话只提示一次「设置保存失败（磁盘只读或空间不足）」。
- P1 增量更新：新增 `core/patch.py`（`SCLPEXE1`，lzma 操作流，前后 sha256 校验、越界检查、原子写 `.new`）和 `scl_patcher.py`（`build-exe`/`compare`/`check`/`apply`）；`fetch_latest_release` 读取 Release 附件 `update.json` 并回退仓库固定路径；`find_patch_for` 按版本串精确匹配；更新下载优先补丁，`正在应用更新补丁…` 状态，成功产出 `SCL/update/Spark Craft Launcher.exe.new`，失败/篡改/截断/无匹配补丁均静默回落全量下载。
- P2 体积：按功能依赖保留背景视频/音乐所需的 QtMultimedia、JPEG/WebP/GIF/ICO 图片插件与 Qt TLS 插件；剔除未使用的 `ui.widgets.update_dialog` 隐藏导入、`sparkler.ico`、pywin32/win32evtlog 与 `_decimal`，并将运行时 ico 精简为常用任务栏尺寸（16–64px）。正式 exe 27,501,034 字节（26.23 MiB），较 DLL12 的 27,864,293 字节净减 363,259 字节，满足 ≤26.3 MiB 目标；补丁 884,688 字节（占全量 3.2%）。
- P3 修复：`sanitize_filename` 过滤控制字符/非法字符、Windows 保留名前置 `_`、UTF-8 ≤200 字节并保留扩展名；Modrinth `get_files` 传 `game_versions`/`loaders` 并做结果兜底过滤；`HttpClient.download/get` 网络异常统一中文摘要失败原因（原始异常仅写日志）；首页版本选择 `_ElidedLabel` 单行省略；版本列表/导航/单选绘制状态配对验证；Java 需求补充 `1.21.12 ~ 1.22` 档位；版本重命名输入与后端均限制 UTF-8 ≤200 字节并提示「名称过长」。

## DLL12 更新

- 构建号：`SCLREL1.11.5.R20261219.RP1.DLL12`；正式 onefile 27,864,293 字节 / zip 27,562,853 字节（SHA256 见顶部表格）。
- 第三方登录：修复侧边栏账号刷新调用 `resolve_current_account` 时把“尚无账号但正在第三方/正版登录”的模式强制回退为离线，导致点击第三方登录后瞬间返回离线无法登录；启动无账号页时仍保留恢复已保存账号/回退离线的修复。
- Win10 圆角：账号页登录模式切换使用自绘 `PillTabButton`（胶囊圆角背景、图标、悬停与选中态全部自绘，支持深浅主题），不再依赖 Win10 下会丢失 `border-radius` 的 QSS `QPushButton:checked`。
- PyInstaller 启动错误：`main.py` 启动即清理 `_PYI_*`/`_MEIPASS*`/`PYINSTALLER_*` 环境变量，`restart_launcher` 使用清理后的环境启动新进程；避免新 onefile 进程复用旧进程的 `_MEI` 临时目录，修复 “Failed to start embedded python interpreter!” 和 “Failed to remove temporary directory”。
- 回归测试：新增第三方登录切换不被侧栏回退、胶囊按钮圆角绘制、重启子进程环境清理测试。

## DLL11 更新

- 构建号：`SCLREL1.11.5.R20261219.RP1.DLL11`；正式 onefile 27,862,252 字节 / zip 27,560,849 字节（SHA256 见顶部表格）。
- 更新体验：检查更新发现新版本后，“检查更新”按钮变为“立即更新”；点击后启动器更新作为下载任务出现在下载管理并同步任务栏绿色进度条，按钮显示“下载中 X%”；下载完成提示“新版本下载完成！点击重启。”，点击按钮或提示可重启安装，未点击时下次启动由已下载标记自动替换；更新下载结束后不再自动强制退出。
- 更新日志：关于页“检查更新”左侧新增“更新日志”按钮，点击后独立 `UpdateLogDialog` 展示最新 Release 更新说明（原更新弹窗中的日志展示迁移至此）。
- 侧边栏账号：新增 `core/account_state.py` 统一解析当前登录状态；当 `login_type` 指向空的微软/第三方账号时自动恢复已保存账号或回退离线，修复侧边栏偶发显示“未登录/第三方登录”、点击账户页返回后才正常的竞态问题。
- 窗口交互：标题栏拖动按显示器帧间隔即时提交位置，减少一帧延迟；Win+D/系统隐藏与任务管理器结束任务（WM_CLOSE/SC_MINIMIZE）触发最小化或关闭动画，并保留恢复动画所需截图。
- 下载速度：新增 `core/transfer_stats.py` 平滑速度跟踪器；修复进度回调在字节数未增长时把速度覆盖为 0 B/s 的问题；下载管理活跃任务无速度采样时显示“—”；版本安装/修复通过 RepairEngine 回传字节统计显示真实速度。

## DLL10 更新

- 构建号：`SCLREL1.11.5.R20261219.RP1.DLL10`；正式 onefile 27,851,802 字节 / zip 27,550,739 字节（SHA256 见顶部表格）。
- 设置页稳定性：修复缺少 `PySide6.QtMultimedia` 时点击设置“个性化”触发 `ModuleNotFoundError` 未捕获异常；`BackgroundMusicPlayer` 支持无 QtMultimedia 的降级运行，播放/暂停/音量/静音/切歌/清空/关闭均为安全空操作，音乐按钮自动隐藏；设置页加载背景与音乐分别容错，音乐不可用时禁用音量/自动播放/后台暂停控件并提示不支持。
- 新闻页容错：`QNetworkReply` 遇到 Qt TLS 初始化失败、SSL 握手失败或证书错误时，自动在后台线程用 Python `HttpClient`（requests，含系统 CA 合并与重试）重新获取新闻 XAML，成功后照常解析、缓存和渲染，避免旧环境因缺少 Qt TLS 插件导致新闻页一直失败。
- 回归测试：新增缺少 QtMultimedia 降级、设置页容错、新闻 TLS 回退分支测试。

## DLL9 更新

- 构建号：`SCLREL1.11.5.R20261219.RP1.DLL9`；正式 onefile 27,848,950 字节 / zip 27,548,014 字节（SHA256 见顶部表格）。
- HTTPS 证书兼容：启动时将 Windows 系统根证书（ROOT 存储中允许服务器认证的证书）与 certifi 根证书合并写入 `SCL/cache/ca_bundle.pem`，并设置 requests/urllib 默认 CA 环境变量；`HttpClient` 与 Minecraft 授权请求显式使用合并后的 CA 包。仍保持完整证书校验，不依赖关闭“验证 HTTPS 证书”；当用户配置了自定义 CA 环境变量时保留用户设置。
- 网络抖动重试：Minecraft 授权接口遇到证书/SSL/连接异常时最多尝试 3 次（退避 0.35s、0.7s，新连接重新解析 DNS 并重新握手）；401 令牌刷新逻辑保持只刷新一次。
- 诊断日志：披风列表刷新与切换披风失败时在 `launcher.log` 记录原始异常，界面仍只显示友好中文提示。

## DLL8 更新

- 披风翻译：每次刷新披风都会重新请求 GitHub 翻译文件，URL 携带唯一时间戳并发送 `Cache-Control: no-cache` / `Pragma: no-cache`，避免 CDN 或本地 HTTP 缓存返回旧翻译。
- 失败回退：翻译下载成功后写入 `SCL/cache/cape_translations.json`（临时文件原子替换）；下载失败、JSON 无效或所有源不可用时使用上一次成功缓存；没有缓存时继续使用 MC 返回的英文别名。
- 错误提示：披风刷新/切换失败统一使用友好中文提示；HTTPS 证书校验失败会提示检查系统时间/网络代理或“验证 HTTPS 证书”设置，不再展示 urllib3/SSLError 原始堆栈。

## DLL7 更新

- 披风：译名从 GitHub 远程 JSON 获取，支持 UUID 前缀与英文 alias 两种匹配；远程文件缺失、网络失败、JSON 异常或单项未翻译时，使用 MC 披风列表返回的英文原名；移除代码内写死的中文披风表与 UUID 排序。
- 披风列表交互：刷新只显示“正在刷新披风列表...”与“刷新成功！”/“刷新失败！原因：...”，不自动弹出选择框；结果按账号缓存，点击“修改披风”直接展示缓存列表（新鲜度取决于最近是否刷新）。
- 崩溃与卡顿修复：披风 Worker 引用保留到 `finished` 后再释放，修复 QThread 仍在运行时被销毁导致的无日志崩溃；平滑滚轮替换动画时及时销毁旧动画并监听控件销毁，修复动画累积。
- 导航与单实例：延后的默认导航页不再覆盖用户刚打开的账户页，主页后台延迟构建时保持当前页面；第二个实例不再提示已启动，改为恢复/置顶已有窗口并播放 Windows 系统提示音。
- 本地主页路径：Custom.xaml 改到 `SCL/Custom.xaml`，不再创建 PCL 文件夹；旧 `PCL/Custom.xaml` 配置直接重定向到新路径，不读取旧文件。

## DLL6 更新

- 预设主页：修复预设卡片与长文本间距、换行文本高度多算一行、折叠文本与 `CanSwap` 收起动画结束后下方留白；回声洞刷新只更换正文并自动回收卡片/根容器高度；修复预设和远程主页强制刷新、清理缓存旧警告与残留“刷新中”按钮；精简预设列表并删除“你知道吗”预设。
- 窗口动画：修复点击最小化/关闭瞬间和从任务栏恢复时的闪屏；新增 Windows 风格关闭窗口动画；修复最小化/恢复期间背景视频与粒子暂停问题。
- 刷新率与背景：动画/视频背景按所有显示器最高刷新率实时调整并跟随显示器变化；视频按源帧率播放，拖动窗口不再冻结。
- 节日特效：雪花在立冬、平安夜/圣诞节（12 月 24–25 日）、跨年 12 月 31 日 18:00–1 月 1 日 06:00 与春节假期（除夕至初五）全天开放；烟花在跨年时段及除夕、正月初一全天开放；新增圣诞树/礼盒/底部彩灯/雪地与春节灯笼/梅花/红包/元宝等装饰，避让菜单栏、标题栏和窗口底部；切后台暂停生成新雪片/烟花并让已有粒子播放完；雪花/烟花按钮仅在对应节日时间开放，节日彩蛋菜单与按钮同步。
- 性能：优化主页图片缩放缓存、PCL 渲染与布局刷新、页面延迟构建和切换流畅度；关闭时安全释放媒体资源。

## DLL54 更新

- 背景视频失败缓存增加解码后端与构建号标记；旧的 WMF 失败记录不再阻止 FFmpeg 重试，`Si.mp4`（HEVC/hvc1）可在 Win10 重新解码。
- 所有 Windows 优先使用随包 FFmpeg 多媒体后端；启动时同时检查插件和 `avcodec/avformat/avutil/swscale/swresample`，任一缺失才退回 WMF。
- 更新包和组件包共用 GitHub 候选线路；自动模式按 Range 测速排序，失败源保留原顺序回退。
- 新增组件清单、严格大小/SHA-256 校验、ABI 校验、Zip Slip/ADS/压缩炸弹防护和原子安装；组件目录被占用时重试并保留 `.bak`。
- 精简 Black 字重子集（保留 UI 常用字符），系统字体优先，缺失时才使用内置字体。
- onefile 从 39,010,885 字节降至 37,695,870 字节，减少 1,315,015 字节。
- 排除未使用的 pydoc/pydoc_data/win32con/win32api 模块。

## DLL53 更新

- 背景视频：Windows 10 优先使用随包 Qt FFmpeg 后端，Windows 11 继续使用 Windows Media Foundation；解决 Win10 WMF 无法解码部分 MP4/H.264 背景视频的问题。
- PCL 主页：完成空白/预设/本地 `PCL/Custom.xaml`/联网四种模式，新增 21 个可见预设、Viewbox 等比缩放、MyCard Grid 叠层、TabControl、命名样式、ImageBrush/渐变、链接与自定义事件。
- 页面交互：修复 PCL 按钮自定义事件被漏解析的问题；支持上一张/下一张、隐藏/显示、刷新、下载等按钮；长简介默认 2 行缩略，点击展开，再次点击收起。
- 页面加载：切换未创建页面时先显示居中加载模块；主页刷新显示“正在刷新主页”；修复黑屏/空内容等待体验。
- 图片与排版：加入加载/失败占位符，按 16:9 预留空间；修复日期条过长、首行缩进、按钮文字裁切、卡片高度裁切和控件错位。
- 下载：主页“下载文件”按钮接入 SCL 下载任务，带来源确认、进度、取消和完成提示。
- 设置与启动：设置页网络/Java/Mod 扫描延迟；启动器打开宽度至少 1200；最大化恢复不再被宽高比修正缩小。
- 保留 DLL52 的新闻图片缓存与刷新冷却修复。

## DLL52 更新

- 新闻图片缓存：图片回包绑定请求时的新闻签名与代际号；卡片重建或手动刷新后，旧请求回包直接丢弃，不再把上一张图写进新缓存。
- 手动刷新：新闻 XAML 未变化时也会重新拉取卡片图片，绕过 `SCL/cache/mcnews_images` 磁盘缓存和 Qt 网络缓存，并原子覆盖旧缓存文件。
- 刷新冷却：手动刷新按钮 5 秒内只能触发一次；请求结束未满 5 秒时按钮保持禁用，冷却结束后自动恢复。
- 失败保护：强制刷新图片失败时保留当前图片，不把正常画面替换成“新闻图片加载失败”。

## DLL51 更新

- 加载器版本列表：列表项字体由默认字号提升到 12pt，使用 Medium 字重，避免展开 Forge/NeoForge/Fabric 等版本后文字过小。
- 图标与行高：加载器图标从 16px 提升到 18px，每行按 32px 计算列表高度，选中和滚动行为不变。
- 保留 DLL50 的背景视频跳过、格式限制与更新器去重修复。

## DLL50 更新

- 背景视频：新增 `SCL/cache/failed_background_videos.json`，黑帧、解码失败、3.5 秒无首帧和启动失败都会记录；下次启动直接跳过，不再反复重试同一文件。
- 背景格式：只识别 Windows Media Foundation 稳定支持的 `.mp4`、`.m4v`、`.mov`、`.wmv`、`.avi`；`.webm`/`.mkv` 不再进入播放列表。
- 失败恢复：跳过失败视频后自动切换下一个可用背景；同名文件被替换后自动解除记录并重新尝试。
- 更新：下载线程已启动更新器时，界面不再二次启动；检测到同版本 pending 时直接退出等待更新器接管，避免 `.exe.new` 被占用后误弹“无法启动更新程序”。
- 更新回执：helper 以目标 exe 的同级目录作为启动器根目录，不再把 `updated_update.json`/日志写进 `SCL/update/SCL`；成功回执会清理旧的 pending/failed。
- 启动兜底：清理更新器异常退出留下的陈旧 pending，当前版本已等于目标版本时补写成功回执。

## DLL49 更新

- 加载器卡片：点击卡片标题、状态文字或空白处均可展开/收起，不再只能点 18px 小箭头。
- 失败/超时状态仍优先执行整组重试，不触发展开。
- 取消按钮和版本列表内部点击保持原有行为。
- 版本列表继续使用 DLL48 的虚拟化平铺列表。

## DLL48 更新

- 版本列表：移除折叠卡和分类 header，改为单层两行列表；所有分类由顶部下拉筛选。
- 性能：使用 `QListWidget + 自定义 Delegate` 虚拟化绘制，只创建可见行；900 条版本初始化约 35ms，避免展开/未加载完卡顿。
- 行样式：46px 行高、34×34 图标、版本号 + 日期/最新标签/愚人节文案；列表使用不透明 `palette(base)` 背景与圆角边框。
- 日期：`releaseTime` 优先，本地时区显示；缺失显示“发布日期未知”。
- 愚人节：删除硬编码版本 ID，改为 seed/cache/远端文案表；4 月 1 日自动分类，新增版本不需改代码。
- 加载器：Forge CurseForge 兜底、NeoForge GitCode/本地安装器兜底、OptiFine 超时缩短；超时阈值 22 秒。
- 社区筛选：来源/排序/分类/名称匹配统一自绘下拉；恢复加载器筛选控件、分类和搜索参数。
- Java/整合包/新闻/列表动画：同步 Java 上下限、整合包图标/名称/Mod 校验、新闻 Archive、统一列表与重试状态。

## DLL47 更新

- 版本列表：新增 Modrinth `tag/game_version` 兜底源。官方、Piston、BMCL、OpenBMCL 全部不可达时，仍能生成 926 条完整版本清单并缓存。
- 版本号映射：`release` / `snapshot` / `alpha` / `beta` 分别映射为正式版、快照、远古 Alpha/Beta；`releaseTime` 使用 Modrinth 日期，最新正式版/快照重新计算。
- 兜底顺序：v1 主源 → v2 主源 → Modrinth 标签源 → 本地缓存；加载状态显示“正在切换备用版本源...”。
- 打包版：修复无本地缓存时首启直接“获取版本列表失败，请检查网络连接”的问题；DLL46 的下拉、加载器、社区筛选修复保持不变。

## DLL46 更新

- 下拉选择：版本类别改为独立自绘按钮 + `Qt.Tool` 弹层，按钮和弹层背景强制不透明；修复“点开又自动收起”；加入箭头旋转和淡入/滑入展开动画。
- 社区资源：来源、排序、分类、名称匹配全部切换为统一自绘下拉；第二行改为版本/分类/名称匹配弹性布局；删除所有社区资源页的“全部加载器”筛选。
- 加载器：Forge 在 BMCL/官方源不可用时回退 CurseForge 公开 modloader 列表；NeoForge 回退 GitCode 标签与本地安装器版本；OptiFine 缩短探测超时，无结果时隐藏而不是超时。
- 加载器 UI：超时阈值从 12 秒调整为 22 秒，避免备用源完成前被误判；加载失败/超时可点击重试，空版本隐藏。
- Java：补齐 Forge/NeoForge/Fabric/OptiFine/LiteLoader 与 26.x JSON 的 Java 上下限；启动和安装统一使用该区间。
- 整合包：扩展图标候选、`iconKey`/远程图标、`pmgl_pack.json` 名称与递归 Mod 数量校验；安装到现有实例前备份，失败不删除。
- 新闻：Archive 使用真实 `EventType/EventData`，支持 JSON/XAML、嵌套分组、缓存与重试；26.1 封面使用官方图并避免占位图缓存。
- 列表/UI：版本列表、资源中心、Mod 管理和主页统一使用动画列表；版本头标签、圆角和展开/收起动画统一；加载失败状态覆盖全页面重试。
- 启动：图形 fatal 先观察窗口稳定性；Java 上下文、版本链和任务栏进度合并；下载/安装阶段与真实 worker phase 对齐。

## DLL45 更新

- 背景视频：固定 Windows Media Foundation，普通/精简构建均排除 FFmpeg 插件和运行库；
  增加后端、插件、错误码和媒体状态日志；只把 Playing/Paused 当作可用状态，失败不再
  让播放按钮来回闪烁；黑帧采样、1.8 秒超时和 InvalidMedia 回退保留。
- 版本安装：官方 Piston/launchermeta、BMCLAPI、OpenBMCLAPI 多源并发查询，逐源记录
  HTTP 状态、耗时和失败原因；v1 不足时再用 v2 和按版本 ID 直取接口；26.3 元数据实测
  3.7 秒获取，114 个 libraries；安装日志 `install_<MC>_<实例>.log` 保证非空，失败清理
  本次新建目录。
- 版本源：设置中的“仅官方源”不再请求镜像；“优先 BMCLAPI”时镜像数据优先；官方和
  镜像使用独立清单缓存；版本列表先显示缓存，刷新失败保留缓存并显示重试。
- `.old`/更新：清理前结束仍从备份运行的进程，父进程结束前校验 exe 路径；失败回执
  在下次启动显示明确原因。
- Mod 统计：递归扫描 `mods` 及 `META-INF/jars`、`jarjar`、`libraries` 嵌套 Jar，
  按 modid 去重；Mod 管理器显示嵌套/系统模块，嵌套项只读；数量与启动器实际加载一致。
- 整合包：支持“安装到现有实例”，校验加载器和 MC 版本，先备份 `mods/config/icon/
  pmgl_pack.json`，失败不删除现有版本；同名实例不再自动生成 `(2)` 副本。
- 版本列表：顶部“最新版本”固定为最新正式版 + 最新预览版；从各自列表排除最新项；
  预览版 pre/rc 排在 snapshot 前；不再显示 `[最新]`、数量或“推荐最佳版本”。
- 新闻：移除硬编码 wiki 入口，使用 `EventType/EventData` 打开内置 ArchiveListPage；
  支持 `VersionArchiveList.json/.xaml`、内部嵌套分组、版本详情、返回链路、缓存和重试；
  只有 `打开网页` 条目允许调用外部浏览器。
- UI：版本详情加载遮罩居中；刷新按钮右对齐；列表选中项和下拉/菜单弹出项圆角；
  返回按钮统一圆形；浅色主题按钮和标题/设置文字可见；清空标题图片立即移除旧图。
- 图形：启动前检查显示适配器，只拦截 Microsoft Basic Display/无适配器；OpenGL/
  Vulkan 失败提示包含实际显卡和建议，不硬改不支持的图形后端。

## DLL44 更新

- 更新残留：`cleanup_old_executable()` 每一轮删除前先结束仍从 `.old` 运行的进程；
  `psutil` 不可用时按文件名 `taskkill /F /IM` 兜底。onedir PowerShell 更新器增加
  当前/父进程等待超时与超时强制结束，只有父进程路径等于当前启动器 exe 才等待/结束；
  删除备份前按 `.old` 路径清理占用进程，清理不完整不再静默返回 0。
- 背景视频：首帧和后续帧做亮度采样，全黑帧不覆盖 fallback；连续黑帧 1.8 秒判定失败，
  `InvalidMedia` 立即回退，停止视频时重置黑帧状态。
- 快照 Mod：保留 `26.4-snapshot-10` 完整版本号；文件按完整 `game_versions` 精确匹配，
  未精确命中时按文件支持的最高版本分组，不再把快照误报为无文件。
- 整合包：导入页支持“新建实例 / 安装到现有实例”；现有实例模式校验加载器和
  Minecraft 版本、跳过加载器安装、保留已有文件，失败不删除整个版本目录。
- 依赖：同时展示 required/optional；Fabric API、Quilt API 归入基础 API 组，
  可选依赖默认折叠。
- UI：删除“版本类型”文字；版本胶囊改为 QPainter 自绘并保留 180ms 切换动画；
  返回按钮继续保持 38×38 自绘圆形。

## DLL43 更新

- 启动优化：背景图首帧后延迟加载、页面按需构建、`showEvent` 单次守卫、导航去重、
  版本扫描单次 JSON 读取与 mtime/size 缓存；源码隔离启动窗口约 0.88–0.98s。
- Windows 原生任务栏进度：新增 `core/taskbar_progress.py`（`ITaskbarList3`），与
  `DownloadManager.snapshot()` 同步，覆盖下载、启动准备和整合包导入；关闭时释放 COM。
- 关闭流程：`shutdown_media()` 停止背景视频/音乐后，再落盘配置/日志并 `os._exit`；
  打包版连续关闭实测约 0.54s，无残留进程。
- 启动修复：目录/JSON 快检后只跑一次 `RepairEngine`；`missing_only` 同时检查已知大小和
  JAR/ZIP 结构；空 classpath 直接报错，不再生成 `-cp ""`；`-Xms` 严格使用用户最小内存。
- UI：正式版/快照版改为圆角胶囊；返回按钮统一圆形；版本列表头改小圆角标签；
  行高统一 38px、图标 20×20；长名称省略+tooltip；未选文件时下载按钮禁用；
  文件列表回顶；适配/其他版本/无文件状态色分级；下载页与详情页进度条统一 12px/6px。
- 运行中删除版本在 Worker 内二次检查；配置保存继续使用 RLock 与原子替换。

## DLL42 更新

- 内存文本统一转换为整数 MB：`3715M`→3715、`3.6G`→3686、`512M`→512；启动参数使用
  `-Xmx3715m` / `-Xms512m` 小写 m，配置保存一律写整数 MB，界面显示仍可为 `3.6G`。
- 导出启动脚本改为 PCL 风格：`chcp 936`、`@echo off`、`title`、启动/退出提示、
  `cd /D`、完整 `java.exe` 命令行和 `pause`；`%` 双写、特殊字符参数加引号，
  超长 classpath 使用 `set "CP=..."` 分段；文件保持 GBK + CRLF。
- Forge / NeoForge 在线安装方式 B 不再使用 Cleanroom，依次回退 BMCL、OpenBMC
  Maven 镜像和官方源。
- 更新回执拆分为 `pending_update.json`（installing）、`updated_update.json`（成功）和
  `failed_update.json`；只有复制并校验成功才写 updated，启动提示只消费 updated。
  onedir 更新不再在 PowerShell 启动后立即清下载标记，失败不会再误报“已成功更新”。
- `staged_download` 默认拒绝空暂存文件（`allow_empty=False`）；`HttpClient._verify`
  对同时提供的 SHA1/SHA256/SHA512 全部校验。
- 版本重命名回滚时，若原配置文件不存在则删除回滚过程中新建的配置，不留下默认配置。
- 设置页分组顶部边距保持 `(24, 16, 24, 18)`，本轮未改 UI 布局。

## DLL41 更新

- CurseForge 镜像请求不再发送 `x-api-key`；搜索、项目详情和分类接口增加镜像回退，
  修复镜像不可用时误显示“无结果”；补齐分页，移除未过滤文件兜底。
- Modrinth 按设置优先镜像或官方，搜索/版本分页使用 100 条偏移；接口错误正常向上抛出，
  不再静默切换不兼容版本。
- 下载统一使用 staged 临时文件与 `.part.meta`（URL/ETag/Last-Modified/哈希绑定），
  校验大小、SHA1/SHA256、zip 结构和目标锁后再原子替换；失败保留旧文件。
- 安装器下载支持 Maven `.sha1` 校验和 zip 校验；Java 运行时先解压到临时目录、校验
  `bin/javaw.exe`/`release`/主版本后再原子换目录，失败自动回滚，启动时清理旧运行时。
- 版本重命名改为 `RenamePlan`：预检所有 JSON/子版本/配置/档案，先备份并写 journal，
  两步提交；任一步失败逆序回滚，崩溃后启动自动恢复。
- 配置写入增加数值校验与钳制：内存上下限、下载线程 1–100、速度非负有限值、
  音量 0–100、窗口尺寸 320–10000；非法值拒绝而不是写入损坏配置。
- 单实例改为互斥锁 + `QLocalServer`/`QLocalSocket` IPC；重复启动会恢复并置顶已有窗口。
- Mod 拖入遇到同名文件先确认，旧文件备份为 `.bak-<时间戳>-<uuid>`，再原子替换。
- 更新检查收集多个发布响应并按 `(版本, DLL_BUILD)` 选择最高；Range 测速排序候选，
  校验 PE 头，更新标记记录附件大小/摘要/本地 SHA256/尝试次数，prepare 失败正确上报。
- 设置页分组顶部边距恢复为 `(24, 16, 24, 18)`，`RoundedGroupBox` 的 `padding-top` 保持 0。
- 修复打包版关闭卡死：`closeEvent` 同步落盘配置/日志后直接 `os._exit`，不再等待
  Qt/WMF 的 `stop/deleteLater/processEvents` 析构；线程回收不再调用可能死锁的
  `QThread.terminate()`。实测打包版点击关闭约 0.5 秒退出（连续 3 次），无隐藏残留进程。

## DLL40 更新

- 媒体后端从 Qt FFmpeg 切换到 Windows Media Foundation，移除 FFmpeg 运行库和插件；Windows N/KN 缺少 Media Feature Pack 时媒体初始化失败会被捕获。
- 移除 PyInstaller Tcl/Tk 闪屏和启动初始化页，窗口直接显示；不再使用整窗 `setWindowOpacity` 渐显，修复启动时透出其他应用文字和 DWM 合成卡顿。
- 新增浅色、深色、中性三套图标；exe/安装器使用中性版，运行中任务栏/Alt-Tab/关于页随主题切换，HICON 替换时释放旧句柄。
- 左上角 BrandLogo 恢复透明火花素材；窗口四角改为 outer 14/inner 13 的填充式 1px 圆角环，修正 border overlay 几何和窗口 mask 半像素裁切。
- 雪花/烟花按屏幕刷新率动态限制到最高 120 FPS，加载动画最高 60 FPS；最小化/隐藏停止动画定时器，支持跨屏 `screenChanged` 与 1 秒轮询。
- 保留 DLL39 的退出稳定性、.old 清理/重启删除、Win10 Fusion/Disabled 调色板、两位小数进度、更新窗口主题、设置间距、左键按钮等修复。
- 新增新闻手动刷新可见反馈：刷新中按钮文案、已是最新提示、失败立即提示、手动刷新后回顶。
- 未知大小下载使用 Content-Length 预检并每约 8MB 复查磁盘余量；最低保留 64MB。

## DLL36 / DLL37 / DLL38 / DLL39 更新

- 导出启动脚本改为 bat 调用启动器 `--launch-b64`，移除 PowerShell / `-EncodedCommand`，
  版本名和参数不进入 cmd。
- 内存配置清洗确保 `-Xms` 不大于 `-Xmx`；限速继续过滤 NaN。
- 正常退出改为 `deleteLater → processEvents → sys.exit`，`os._exit` 仅保留为超时兜底；
  更新替换 exe 的路径仍立即退出。
- 整合包解压移除固定单文件/总大小/压缩比上限，仅保留 zip-slip 和磁盘余量检查
  （含 10% 预留）；manifest 嵌套过深转为可读错误。
- JVM 参数解析支持单双引号；导出脚本继续兼容 authlib-injector 和本地代理参数。
- 关于页 Gubwon 头像改用账户页同款 3D 皮肤渲染，内置完整皮肤；mc-heads 403 时
  自动回退 minotar/mineskin，且只有全部来源失败才记录警告。
- Mod 详情页来源按钮按项目实际来源显示；只有 Mod 显示 MC 百科，点击后解析
  `class/{id}.html` 直接打开详情页（参考 PCL 的 WikiId 思路）。
- 设置页 TAB 标签栏与内容之间的空白带、折叠列表展开/收起残影已处理。
- 当前版本高于已发布正式版时，显示白色可点击提示，引导下载最新正式版。
- 更新附件选择跳过 `.bak`/`.old` 备份，避免自动更新下载到旧构建。
- DLL37 按指定值恢复设置页顶部间距为 24px，设置分组顶部内边距改为 0，调整卡片标题与内容的首行布局。
- DLL38 按 PCL CE 的检测顺序补齐 MCBBS、HMCL modpack.json、MultiMC 无 instance.cfg、manifest addons 等格式；数据包下载不再检测/要求世界，默认保存到游戏目录并支持选择世界 datapacks；无已安装游戏时允许下载整合包；Mod 拖入支持 .disabled/.old 恢复为 jar。
- DLL39 游戏设置 TAB 增加 24px 顶部间距；增加按钮只响应左键；关闭时不再同步 setSource，watchdog 提前到媒体清理之前；旧 exe 清理增加启动/退出快速尝试与更密的首次重试；下载进度统一显示两位小数；更新窗口适配深浅主题，自动重启时按钮显示“正在重启...”并禁用；Win10 使用 Fusion 基础样式并补齐 Disabled 调色板。

## 启动性能

在 Windows 11、当前开发机的实测：

| 场景 | 窗口可见 | 外部消息可响应 |
|---|---:|---:|
| 安装后首次启动（安装器已预热） | 1.10s | 1.29s |
| 后续启动 | 1.03–1.06s | 1.03–1.24s |
| DLL43 onefile 冷启动（当前开发机实测） | 约 1.06–1.21s | - |
| DLL42 onefile 冷启动（历史实测） | 约 1.3s | - |
| DLL41 onefile 冷启动（历史实测） | 约 1.2s | - |
| DLL40 onefile 冷启动（历史实测） | 约 1.5s | - |
| DLL40 `--prewarm` | 约 1.47s | - |

启动优化做法：

1. 主页、版本选择器、账号刷新、背景音乐、非当前页面全部延迟到窗口显示后创建；
2. 侧栏和账户页共用 `ui/widgets/avatar_label.py`，不再因侧栏头像导入整个账号页；
3. 安装器在文件写入后执行一次 `--prewarm`：只加载模块和 Qt，不建窗口、不读账号配置，减少 Windows 首次执行扫描的影响；
4. 无边框窗口的原生图标在 `show()` 后设置，避免提前调用 `winId()` 创建两次原生窗口；
5. 保留启动淡入、页面切换动画、SCL 数据结构、所有页面和下载/启动逻辑。

## V1.11.7 稳定性与头像修复

- 修复模组/整合包等浏览页反复切换时 `SearchWorker` 被 `QThread.terminate()` 强制终止、
  `finished` 不触发导致线程对象和请求上下文线性累积的问题；现在只协作取消，
  线程自然收尾。
- 快速切页回归：60 组往返后 QThread 稳定为 0，RSS 不再线性增长；打包版模组页
  85 次往返后线程约 21–27、句柄约 1390，保持稳定。
- `.old` 清理改为后台多轮重试（0/5/15/30/60/120 秒），并在日志中记录仍被占用的
  文件；杀软/旧进程释放句柄后会自动删除。
- 这项修复同时解决了 Windows 资源耗尽事件中启动器进程占用约 38GB 提交内存的问题。
- 离线随机默认皮肤现在按玩家名固化：同一账号首次抽到 Steve/Alex 后写入
  `offline_default_skins`，之后每次进入账号页/启动游戏保持一致。
- 皮肤缓存加入 PNG 尺寸校验；损坏缓存会被删除并重新拉取。
- 修复 96x96 网络头图被写进 `microsoft_avatar_*.png` 后长期平铺的问题：只有
  64 基准完整皮肤才进入 3D 缓存，头图另存 `*_head.png`；命中缓存也会先校验尺寸。
- 头像网络请求增加代际号：`set_image_url`/`set_skin_file` 会取消上一轮请求，晚到的
  2D 头图不会再把已显示的 3D 皮肤覆盖回平面。
- 正版/第三方皮肤 worker 增加 generation、账号 key 和 refresh token 校验；
  切号或重复刷新后旧结果直接丢弃。
- 账户页按账号保留最近一次 3D/2D 头像源；切回同一账号不再重新走
  “史蒂夫 → 2D”，只更新文字并在后台静默刷新。
- 第三方浏览页缓存命中也会后台校验更新；切号/登录会绕过 30 秒冷却。
- 正版档案超时降至 12 秒，纹理下载单独 5 秒；手动刷新不再被旧 worker 挡住。
- 正版/第三方完整皮肤刷新成功后优先覆盖旧缓存，侧栏和账户页统一使用 3D 源。
- 正版皮肤资料刷新失败会做 2 次退避重试；切换登录方式后旧线程结果不会再覆盖
  当前账号头像。
- 正版/第三方网络头像都失败时显示通用人物占位，不再用史蒂夫冒充“加载成功”；
  离线 premium 下载失败则回退本地默认皮肤的 3D 渲染，并自动重试一次。

## 安装/升级/卸载与 SCL

- `SCL/` 是用户数据目录（配置、账号、皮肤、缓存、日志、更新记录），安装、覆盖升级、
  自动更新、卸载都不会删除它。
- 卸载只清理 `_internal/`、启动器 exe、旧 `.old` 备份和安装清单中的快捷方式；
  `SCL/`、`.minecraft/` 会保留。
- 覆盖升级先清理旧 `_internal/`，避免旧 DLL/Qt 插件与新版本混用。
- 安装器检测到启动器正在运行时会要求先退出，不会替换正在使用的文件。
- 安装器使用固定的 Inno `AppId`，后续版本可原位覆盖升级。

## onedir 自动更新

下载完成后根据当前安装形态选择附件：

- onedir 安装：优先 `*-onedir.zip`；
- onefile 便携版：优先非安装器 exe，再回退 zip。

onedir 更新流程：

1. 安全解压到 `SCL/update/onedir_new`（拒绝 zip slip、`SCL/` 用户数据和异常体积）；
2. 校验启动器 exe 的 `MZ` 头和 `_internal/` 内容；
3. PowerShell 更新器等待旧进程退出；
4. 把当前 `_internal`、exe 备份为 `.old`，复制新目录；
5. 启动新版本；成功则清理备份，失败则恢复旧版本；
6. 下次启动清理残留 `_internal.old`。

更新器只在 `SCL/update` 下工作，不会移动或覆盖 `SCL/` 用户数据。

## 体积构成与媒体后端

DLL39 onefile 为 36,662,822 字节；DLL44 为 29,926,348 字节，减少
6,736,474 字节（18.37%），落在 28–30 MB 目标区间；相比 DLL43 增加
11,742 字节，来自更新器清理、黑帧检测、整合包实例选择和依赖分组逻辑。主要变化：

- 移除精简 FFmpeg 运行库（约 4.5 MB 压缩后）；
- 移除 PyInstaller Tcl/Tk 闪屏（约 1.5 MB 压缩后）；
- 保留 WMF 插件 `windowsmediaplugin.dll`；
- 保留 `qgif/qico/qjpeg/qwebp` 四个静态图片插件；
- 字体仍只打包 HarmonyOS Sans SC Medium/Black 两个字重，但运行时优先使用
  系统 Microsoft YaHei UI / Segoe UI，内置字体只作为系统字体缺失时的回退；
- 重复的 VC 运行时按文件名只保留一份。

媒体播放改走 Windows Media Foundation：

- MP4/H.264/AAC、MP3、WAV、M4A 等 Windows 自带格式正常播放；
- 背景视频只枚举 `.mp4`、`.m4v`、`.mov`、`.wmv`、`.avi`；WebM/MKV 不再作为背景视频尝试；
- WebM/OGG/Opus 等格式在未安装系统解码器时可能无法播放，音乐播放器会报错但不会崩溃；
- Windows N/KN 需要安装 Media Feature Pack；未安装时背景视频/音乐初始化失败会被捕获，
  不影响启动器其他功能；
- 必须在任何 `PySide6.QtMultimedia` 导入前设置 `QT_MEDIA_BACKEND=windows`。

## 图标

- `sparkler_neutral.ico`：编译进 PE，用于 exe 文件和固定到任务栏的快捷方式；
- `sparkler_light.*` / `sparkler_dark.*`：运行中任务栏、标题栏、Alt-Tab、BrandLogo、关于页；
- 运行时切换只替换 QIcon/HICON，不修改 exe、.lnk 或 Windows 图标缓存；
- HICON 每次切换后销毁旧句柄，任务栏刷新使用 `WM_SETICON + SetClassLongPtrW + SetWindowPos(SWP_FRAMECHANGED)`。

## 启动流程

不显示额外的启动闪屏或初始化页。窗口创建后直接构建主页，目录迁移和游戏目录扫描
仍在主窗口构造前完成；侧栏左上角 BrandLogo 继续使用原来的透明火花素材，不套用
圆角底板图标。

## 构建

环境：Python 3.10、PySide6 6.11.1、PyInstaller 6.21、Inno Setup 6.7.4。

```powershell
cd D:\PMGL
python build_onedir.py                  # onedir + 更新 zip + 安装包（内部/回滚）
python build_slim.py                    # onefile 便携版 + zip
```

`build_onedir.py` 会：

1. 用 `SparkCraftLauncher.slim_onedir.spec` 构建；
2. 校验 exe、`_internal/`、静态图片插件、WMF 插件、主题图标、无 FFmpeg、无 UPX、
   无旧 CurseForge Key；
3. 生成 `dist_installer/SparkCraftLauncher-V{版本}-onedir.zip`；
4. 调用 Inno Setup 生成安装包；
5. 输出体积和 SHA256。

`build_slim.py` 会校验 onefile 中的 WMF 插件、图片插件、主题图标、VC 运行时去重、
无 FFmpeg/Tcl-Tk、无 UPX 和旧 Key。

`INNO_SETUP_ISCC` 可指定 `ISCC.exe` 路径；找不到时只跳过安装包生成。
安装包语言文件为 `installer/ChineseSimplified.isl`。

## 回滚

用户数据不需要回滚：

1. 重新运行旧版安装包覆盖安装，或把旧版 onedir 目录中的 exe 与 `_internal/` 替换回去；
2. 保留 `SCL/` 不动；
3. 若自动更新失败，更新器会恢复 `.old` 备份；启动后也会清理残留备份。

## 风险说明

- 未做 Authenticode 签名，SmartScreen/杀软提示不会因瘦身或 onedir 消失。
- WMF 的可用格式取决于 Windows 版本和系统解码器；Windows N/KN 未安装 Media
  Feature Pack 时媒体功能不可用，但启动器其余功能不受影响。
- 安装器预热只加载模块，不创建窗口、不读取账号配置；若在异常环境被安全软件拦截，
  仍可手动运行启动器，功能不受影响。
