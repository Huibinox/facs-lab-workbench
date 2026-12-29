FACS Lab Workbench 6.0.1.0 正式版
作者 Guibin Huang

部署
1. 保留 V5.5 程序和原始数据，先另做完整备份。建议先用数据副本试运行，核对人员、样本、排班、待办、库存、工作量与档案。切换时关闭旧版，避免混用。
2. 将完整版解压至共享盘专用的 01-Install。FACS-Setup.exe、Workbench.zip、release.txt、release.sig 放在同一级，不拆开内部 ZIP。安装目录仅由发布者维护。
3. 各电脑需已安装 Python 3.11+、openpyxl 3.1.x、Tk、Chrome 或 Edge。用户直接在共享盘运行 FACS-Setup.exe，程序安装至本机。若公司阻止运行，请交 IT 部署。
4. 首次启动选择共享盘 FACS Lab Data 总目录，包含 Schedule、Samples、Team、Assay。旧版分散目录不会自动合并。空目录仅供新建库。不要选 01-Install 或体验版 TestData。
5. 从左下角选择本人。后续用桌面正式版图标。更新检查以安装来源为准，网络慢可能本次跳过。V5.5 及体验版均需首次安装完整版。正式版后续更新由管理员替换 01-Install 中的 Workbench.zip、release.sig，最后替换 release.txt。不要覆盖业务数据。
6. 共享目录不可达时恢复连接后重试。每天启动时尝试备份 Schedule、Team、Samples 的 JSON 到 Backups，不自动删除。按文件复制，不保证全库同一时刻，不含原始表格及档案。定期另做异地完整备份。
7. PDF 工具需本机 SumatraPDF，可在页面指定程序。先试运行检查文件头，选择真实打印机，勾选后批量提交。超长路径列表自动分批。停止仅影响尚未提交的批次。异常时先核对 Windows 打印队列，防止重复。
8. 今日团队状态按电脑时间和在职 Analyst 推算，不代表实际考勤。下午休息统计与 13:00–17:30 有交集且非全天的已批人员。当前可安排为在职扣除当前已批休息及正在做实验的人员。SA 以每项目 4 人时估算，空档和需求分开显示。
