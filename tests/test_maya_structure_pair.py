import json

import pytest

from research.maya_structure_pair import compare, records


def test_shifted_commands_and_private_content(tmp_path):
    base = tmp_path / "v1.ma"
    target = tmp_path / "v2.ma"
    header = b"//Maya ASCII scene\r\n"
    commands = (b'createNode animCurveTL -n "PRIVATE";\r\n'
                b'setAttr ".privateAttr" -type "string" "semi; quote \\" //\n/* text */";\r\n'
                b'/* embedded ; */ setAttr -s 2 ".ktv[0:1]" 1 2\n3 4;\r\n')
    base.write_bytes(header + commands)
    target.write_bytes(header + b"// changed header\r\n" + commands)
    report = compare(base, target)
    groups = report["target"]["by_category"]
    assert groups["setAttr_key_values"]["records"] == 1
    assert groups["setAttr"]["records"] == 1
    assert groups["createNode_animation_curve"]["records"] == 1
    assert sum(report["target_overlap"].values()) == target.stat().st_size
    assert report["top_shifted_command_offsets"][0]["target_minus_base_bytes"] == 19
    assert "PRIVATE" not in json.dumps(report)
    assert "privateAttr" not in json.dumps(report)
    same = compare(base, base)["target_overlap"]
    assert same["same_offset_bytes"] == base.stat().st_size


def test_incomplete_command_is_reported():
    with pytest.raises(ValueError, match="Unterminated"):
        list(records(b'//Maya ASCII scene\nsetAttr ".s" "ends;'))
