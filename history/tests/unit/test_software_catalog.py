"""软件目录（software_catalog）的契约测试。

守护三件事：核心条数不少于 20、每个流程环节都有覆盖、自研接入位可以注册并
在状态流转后进入服务集合。清单被误删条目时测试先失败，而不是等到对外汇报。
"""

import pytest

from epitoperank.peptide import software_catalog as catalog


def test_core_catalog_has_twenty_entries():
    """核心清单必须凑满 20 条，否则对外服务完整度不成立。"""
    assert len(catalog.SOFTWARE) >= 20
    catalog.assert_catalog_sane()


def test_every_stage_is_covered():
    """从切割到验证的 8 个环节都必须至少有一个核心软件。"""
    grouped = catalog.by_stage()
    empty = [stage for stage, items in grouped.items() if not items]
    assert empty == [], f"以下环节没有可用软件: {empty}"


def test_catalog_keys_are_unique():
    """核心与备选池的 key 不能重复，否则注册表会被覆盖。"""
    keys = [item.key for item in (*catalog.SOFTWARE, *catalog.RESERVE_POOL)]
    assert len(keys) == len(set(keys))


def test_entries_declare_mhc_class():
    """每个条目都必须声明 MHC-I / II 支持范围。"""
    for item in catalog.all_entries(include_reserve=True):
        assert item.mhc_class, item.key
        assert set(item.mhc_class) <= {1, 2}, item.key


def test_reserve_pool_does_not_inflate_core_count():
    """备选池不进入核心清单，避免"看起来 24 个"的虚报。"""
    core = {item.key for item in catalog.all_entries(include_reserve=False)}
    reserve = {item.key for item in catalog.RESERVE_POOL}
    assert reserve.isdisjoint(core)
    assert len(core) == len(catalog.SOFTWARE)


def test_builtin_entries_point_to_an_adapter():
    """已内置的条目必须写明适配器位置，否则无从排查线上问题。"""
    for item in catalog.all_entries(include_reserve=True):
        if item.status == catalog.STATUS_BUILTIN:
            assert item.adapter, f"{item.key} 标记为已内置但没有 adapter 说明"


def test_license_status_is_declared():
    """许可状态只能是 verified / pending，防止漏填被当成已确认。"""
    for item in catalog.all_entries(include_reserve=True):
        assert item.license_status in {"verified", "pending"}, item.key


def test_custom_registration_and_status_transition():
    """自研软件可注册为预留位，通过测试后再切换为已内置。"""
    entry = catalog.register_custom(
        key="zhang_yinghai_demo",
        name="自研呈递模型（示例）",
        stage="presentation",
        owner="张英海团队",
        note_zh="演示预留位",
        note_en="demo slot",
        adapter="epitoperank/peptide/demo.py:predict",
    )
    assert entry.self_developed is True
    assert entry.status == catalog.STATUS_RESERVED
    assert catalog.entry("zhang_yinghai_demo").stage == "presentation"

    updated = catalog.mark_status("zhang_yinghai_demo", catalog.STATUS_BUILTIN)
    assert updated.status == catalog.STATUS_BUILTIN
    assert catalog.coverage()["custom_total"] >= 1
    assert any(item.key == "zhang_yinghai_demo" for item in catalog.all_entries(include_reserve=False))
    assert not any(
        item.key == "zhang_yinghai_demo"
        for item in catalog.all_entries(include_reserve=False, include_custom=False)
    )


def test_duplicate_custom_key_is_rejected():
    """重复注册同一个 key 必须报错，而不是静默覆盖已有条目。"""
    with pytest.raises(ValueError):
        catalog.register_custom(key="netmhcpan", name="重复", stage="binding")


def test_unknown_stage_is_rejected():
    """环节枚举之外的注册请求必须立刻失败。"""
    with pytest.raises(ValueError):
        catalog.register_custom(key="bad_stage", name="错误环节", stage="not-a-stage")


def test_coverage_reports_pending_licenses():
    """覆盖度摘要要能量化"有多少条许可待核对"，供选型汇报引用。"""
    summary = catalog.coverage()
    assert summary["core_total"] >= 20
    assert summary["uncovered_stages"] == []
    assert isinstance(summary["license_pending"], list)


def test_english_license_label_has_no_cjk():
    """英文材料的许可列不得混入中文，否则对外文档不可用。"""
    for item in catalog.all_entries(include_reserve=True):
        label = catalog.license_label(item, "en")
        assert all(ord(char) < 0x2E80 for char in label), f"{item.key}: {label}"
