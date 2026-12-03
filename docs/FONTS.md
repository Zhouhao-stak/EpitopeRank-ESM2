# 字体使用与分发记录

核对日期：2026-12-02。

前端没有 `@font-face` 或远程字体下载，也没有自带 TTF/OTF/WOFF。CSS 中的 Segoe UI、微软雅黑、苹方等只是请求使用用户设备已有字体，不复制字体文件，不能据此宣称这些商业字体可以自由再分发。

微软允许网页通过 CSS 字体栈指定设备已有的系统字体；复制系统字体进安装包则需另行核对授权：[微软字体分发 FAQ](https://learn.microsoft.com/en-us/typography/fonts/font-faq)。

绘图通过 Matplotlib 使用 DejaVu Sans，数学公式使用 DejaVu Sans 字形集合。桌面打包限制为 DejaVu 字体与许可证文本，不再顺带收集 Computer Modern、STIX、LastResort 等字体。DejaVu 允许商业软件随包分发，但须保留版权和许可，不可单独出售字体：[上游完整许可](https://github.com/dejavu-fonts/dejavu-fonts/blob/master/LICENSE)。安装包中的 `LICENSE_DEJAVU` 必须保留。

PDF 当前使用 ReportLab 的标准字体或 CID 字体映射，不额外嵌入 Windows 中文字体。ReportLab 的 AFM 和许可文本继续保留。

已按单文件 spec 重新构建 `dist/EpitopeRank-Desktop-ESM2.exe`，归档检查确认字体文件仅包含 DejaVu 系列，未再收集 STIX、Computer Modern 或 LastResort 字体；旧 portable 版本已删除。构建记录及 SHA-256 见 `history/onefile-build.json`。
