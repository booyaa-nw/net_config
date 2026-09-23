"""Managed Switch(MSW)1台分の情報を保持するデータクラス。

旧実装(`D:\\opt\\work\\phy\\booyaa\\src\\booyaa\\ftnt\\msw\\model\\msw_info.py`)の
フィールド構成を踏襲しつつ、`net_config.ftnt.fgt.model.fgt_info.FgtInfo`と同様の
命名(`node_info_flg`に型アノテーションを付ける等)に揃えた
(architecture/config-backup-design.mdの「移植時の変更点」1.で指摘されていた
アノテーション欠如バグを、MSW側では最初から踏まないための対応)。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class MswInfo:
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

    # `execute switch-controller get-conn-status`から分かる接続状態
    # (`net_config.ftnt.fgt.cli.execute.switch_controller_conn_status.MswConnStatus`
    # 参照)。ログイン前から分かる情報として保持しておく。
    auth_state: str = ''
    status: str = ''

    node_info_flg: bool = False
