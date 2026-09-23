"""FortiAnalyzer 1台分の情報を保持するデータクラス。

`net_config.ftnt.fgt.model.fgt_info.FgtInfo`と同様の構成。FAZはHA/VDOM/MSWの
いずれも今回のバックアップ用途では扱わないため、それらに相当するフィールドは
持たない(将来必要になった時点で追加する)。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FazInfo:
    hostname: str = ''
    addr: str = ''
    user: str = ''
    password: str = ''
    alias: str = ''
    ssh_port: int = 22

    serial: str = ''
    version: str = ''
    major: str = ''
    minor: str = ''
    patch: str = ''
    build: str = ''
    model: str = ''

    node_info_flg: bool = False
