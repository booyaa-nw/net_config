"""FortiGate 1台分の情報を保持するデータクラス。

旧実装(`D:\\opt\\work\\phy\\booyaa\\src\\booyaa\\ftnt\\fgt\\model\\fgt_info.py`)から
そのまま移植。フィールド構成は変更していない(MSW関連フィールドは将来
`net_config.ftnt.msw`実装時に使う想定でそのまま残してある)。
"""
from dataclasses import dataclass, field


@dataclass
class FgtInfo:
    hostname: str = ''
    addr: str = ''
    user: str = ''
    password: str = ''
    alias: str = ''
    ssh_port: int = 22
    https_port: int = 443

    serial: str = ''
    version: str = ''
    major: str = ''
    minor: str = ''
    patch: str = ''
    build: str = ''

    model: str = ''
    config: str = ''

    manage_vdom: str = 'root'
    vdom_mode: str = 'no-vdom'

    ha_mode: str = ''
    ha_role: str = ''
    ha_mgmt_status: str = ''
    ha_mgmt_interfaces: list = field(default_factory=list)
    exsist_secondary: bool = False

    secondary_hostname: str = ''
    secondary_serial: str = ''
    secondary_ha_mode: str = ''
    secondary_ha_role: str = ''
    secondary_cluster_index: str = ''
    cluster_index: str = ''

    msw_list: list = field(default_factory=list)

    node_info_flg: bool = False
