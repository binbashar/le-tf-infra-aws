"""Tests for the lock file guardrail."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import check  # noqa: E402

TOFU_LOCK = 'provider "registry.opentofu.org/hashicorp/aws" {\n  version = "5.100.0"\n}\n'
LEGACY_LOCK = 'provider "registry.terraform.io/hashicorp/aws" {\n  version = "4.67.0"\n}\n'


def _layer(tmp_path, rel, lock=None):
    directory = tmp_path / rel
    directory.mkdir(parents=True)
    (directory / "config.tf").write_text("", encoding="utf-8")
    if lock is not None:
        (directory / check.LOCK_FILE).write_text(lock, encoding="utf-8")
    return directory


def test_disabled_layer_forms():
    assert check.is_disabled_layer("apps-devstg/us-east-1/databases-mysql --")
    assert check.is_disabled_layer("apps-devstg/us-east-1/databases-dynamodb--")
    assert check.is_disabled_layer("apps-devstg/us-east-1/databases-mysql -- ")
    assert check.is_disabled_layer("shared/us-east-1/tools --/nested")
    assert not check.is_disabled_layer("shared/us-east-1/base-network")
    assert not check.is_disabled_layer("shared/us-east-1/k8s-eks-v1-17")


def test_active_layer_dirs_skips_disabled_and_vendor(tmp_path):
    _layer(tmp_path, "shared/us-east-1/base-network")
    _layer(tmp_path, "shared/us-east-1/old --")
    _layer(tmp_path, "shared/us-east-1/old2--/nested")
    _layer(tmp_path, "shared/us-east-1/a/.terraform/modules/x")
    _layer(tmp_path, "@bin/scripts/fixture")
    assert list(check.active_layer_dirs(str(tmp_path))) == ["shared/us-east-1/base-network"]


def test_passes_when_every_active_layer_has_a_tofu_lock(tmp_path, capsys):
    _layer(tmp_path, "shared/us-east-1/a", TOFU_LOCK)
    _layer(tmp_path, "shared/us-east-1/b --")  # disabled, no lock: fine
    assert check.main(["--root", str(tmp_path)]) == 0
    assert "OK" in capsys.readouterr().out


def test_fails_on_missing_lock(tmp_path, capsys):
    _layer(tmp_path, "shared/us-east-1/a", TOFU_LOCK)
    _layer(tmp_path, "network/us-east-1/client-vpn")
    assert check.main(["--root", str(tmp_path)]) == 1
    assert "network/us-east-1/client-vpn" in capsys.readouterr().out


def test_fails_on_legacy_registry_entries(tmp_path, capsys):
    _layer(tmp_path, "shared/us-east-2/container-registry", LEGACY_LOCK)
    assert check.main(["--root", str(tmp_path)]) == 1
    assert "registry.terraform.io" in capsys.readouterr().out
