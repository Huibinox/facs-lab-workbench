# FACS Lab Workbench V5.4.1

V5.4.1 在首页增加单机流式通道速查与双值 CV。仪器参考配置以 BD 指南为基础，选择通道时请核对本机 FACSDiva 的激光和滤光片。双值 CV 使用样本标准差（n−1）。已有 V5.4 可关闭 Workbench 后使用首页更新包替换 `app/home.html`。

## Windows 安装

1. 把 ZIP 解压到新的本地目录。安装 Python 3.11 或更新版本，以及 Google Chrome。
2. 首次安装时，在解压目录运行 `py -3 -m pip install -r app/requirements.txt`。
3. 双击 `Start-Workbench.bat`。首次使用时，在共享设置选择姓名并配置 Schedule、Samples、Team 和 Assay 目录。PDF 打印需要本机的 SumatraPDF。

## 从 V5.3 升级

退出 Workbench 后，从新的解压目录启动。启动器沿用 People 版使用的本机设置位置 `%LOCALAPPDATA%\FACS-Workbench-V4`。从直接运行 `app/workbench.py` 的旧安装升级时，启动器会将未配置的模块设置从标准本机位置带入。打开共享设置，核对每个数据目录后再录入。ZIP 不含实验室数据，无需把旧记录复制进 ZIP。保留 V5.3 程序目录可退回旧版。

## 合并内容

- People V5.2 完整基础包和 V5.3 更新包。
- V5.3 个人看板 5g 的五模块首页，以及随后发布的逐页外观和 PI 配色更新。
- V5.3 Assay 列表缓存、并行元数据读取和试剂盒移除更新。
- 首页样本卡显示项目号中间六位与截止时间。

## V5.4 后端改动

- 样本事件未改变时复用重放结果和已解析的截止时间。每次刷新仍从共享目录检查事件变化，并重新计算当前状态。
- 首页只取 24 小时内到期总数和最近的四条。样本管理页继续返回完整明细。
- Assay 索引写入失败时回滚本次新增的快照和可确认未提交的可见副本。结果无法确认时保留文件。该机制处理程序捕获的失败，强制结束进程后的恢复仍需后续工作。

应用代码与启动脚本均在 ZIP 内。使用 `py -3 tools/build_release.py 路径到输出ZIP` 可从该目录重新打包。
