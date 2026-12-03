"""中文维护说明：保护清理后的字体收集边界和设置页入口。"""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("spec", ["EpitopeRank-Desktop-OneFile.spec", "EpitopeRank-Desktop-Onedir.spec"])
def test_font_filter_keeps_license_and_drops_unneeded_families(spec):
    """无需运行打包器，直接验证实际 spec 中的字体筛选函数。"""
    tree = ast.parse((ROOT / "packaging" / spec).read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if
             isinstance(node, ast.FunctionDef) and node.name == "_keep_bundled_font" or
             isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "_FONT_KEEP_EXACT" for t in node.targets)]
    namespace = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), spec, "exec"), namespace)
    keep = namespace["_keep_bundled_font"]
    prefix = "matplotlib/mpl-data/fonts/ttf/"
    assert keep(prefix + "DejaVuSans.ttf")
    assert keep(prefix + "LICENSE_DEJAVU")
    assert not keep(prefix + "STIXGeneral.ttf")
    assert not keep(prefix + "cmr10.ttf")
    assert not keep(prefix + "LastResortHE-Regular.ttf")
    assert keep("some_other_package/data.txt")


def test_settings_has_no_removed_mcp_console_calls():
    """设置页不得调用已移除的 MCP 接口或不存在的控件。"""
    source = (ROOT / "epitoperank/interface/web_ui.py").read_text(encoding="utf-8")
    assert "loadMcpServers" not in source
    assert "fetch('/api/mcp/" not in source
    assert "animateWorkspace(" not in source
