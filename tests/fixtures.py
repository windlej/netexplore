"""Shared fixtures for platform tests: representative vendor CLI output."""

from __future__ import annotations

CISCO_IOS_RUNNING = """\
Building configuration...

Current configuration : 4200 bytes
!
version 15.2
service timestamps debug datetime msec
service timestamps log datetime msec
!
hostname core-rtr01
!
enable secret 5 $1$abcd$efgh
!
interface GigabitEthernet0/0
 ip address 10.0.0.2 255.255.255.0
!
interface GigabitEthernet0/1
 description uplink to core-sw01
 switchport trunk allowed vlan 1,10,20
 switchport mode trunk
!
vlan 10
 name SERVERS
!
vlan 20
 name DMZ
!
end
"""

CISCO_IOS_VERSION = """\
Cisco IOS Software, C2960X Software (C2960X-UNIVERSALK9-M), Version 15.2(2)E7, RELEASE SOFTWARE (fc1)
Technical Support: http://www.cisco.com/techsupport
Copyright (c) 1986-2018 by Cisco Systems, Inc.
Compiled Wed 15-Jan-18 09:38 by prod_rel_team

ROM: Bootstrap program is C2960X loader
"""

CISCO_IOS_VLAN_BRIEF = """\
VLAN Name                             Status    Ports
---- -------------------------------- --------- -------------------------------
1    default                          active    Gi0/0, Gi0/1, Gi0/2
10   SERVERS                          active    Gi0/3, Gi0/4
20   DMZ                              active    Gi0/5
1002 fddi-default                     act/unsup
1003 token-ring-default               act/unsup
"""

CISCO_IOS_CDP_DETAIL = """\
-------------------------
Device ID: dist-sw01
Entry address(es):
  IP address: 10.0.2.5
Platform: cisco WS-C2960X,  Capabilities: Switch IGMP
Interface: GigabitEthernet0/1,  Port ID (outgoing port): GigabitEthernet0/24
Holdtime : 148 sec

Version :
Cisco IOS Software, C2960X Software (C2960X-UNIVERSALK9-M), Version 15.2(2)E7
-------------------------
Device ID: edge-fw01
Entry address(es):
  IP address: 10.0.1.1
Platform: fortinet FG-100F
Interface: GigabitEthernet0/0,  Port ID (outgoing port): port1
Holdtime : 178 sec
"""

CISCO_IOS_INT_STATUS = """\
Port         Name               Status       Vlan     Duplex  Speed   Type
Gi0/0        wan link           connected    1        a-full a-1000  10/100/1000BaseTX
Gi0/1        uplink to sw       connected    10       a-full a-1000  10/100/1000BaseTX
Gi0/2                           notconnect   1        auto    auto    10/100/1000BaseTX
"""

CISCO_NXOS_VERSION = """\
Cisco Nexus Operating System (NX-OS) Software
TAC support: http://www.cisco.com/tac
Documents: http://www.cisco.com/en/US/products/ps9372/tsd_products_support_series_home.html
Copyright (c) 2002-2019, Cisco Systems, Inc. All rights reserved.
The copyrights to certain works contained in this software are
owned by other third parties and used only under license.

Software
  BIOS:      version 07.63
  loader:    version N/A
  kickstart: version 9.2(4)
  system:    version 9.2(4)
  NXOS Switch 9000 is the mandatory platform
  I2C:       version N/A
  system image file is: bootflash:///n9000-dk9.9.2.4.bin
"""

CISCO_NXOS_CDP_DETAIL = CISCO_IOS_CDP_DETAIL

CISCO_NXOS_INT_STATUS = """\
Port         Name               Status    Vlan  Duplex  Speed   Type
Ethernet1/1  uplink to spine    connected 10    full    10G     10G-SFP+
Ethernet1/2                      connected 1     full    10G     10G-SFP+
Ethernet1/3                      disabled   --    full    10G     10G-SFP+
"""

JUNIPER_CONFIG = """\
## Last commit: 2024-03-01 12:00:00 UTC by admin
##
version 22.4R3.9;
system {
    host-name core-jr01;
    root-authentication {
        encrypted-password "$6$abc";
    }
}
interfaces {
    ge-0/0/1 {
        description uplink-to-core;
        unit 0 {
            family inet {
                address 10.0.3.1/24;
            }
        }
    }
}
"""

JUNIPER_VERSION = """\
Hostname: core-jr01
Model: mx480
Junos: 22.4R3.9
JUNOS Software Release [22.4R3.9]
"""

JUNIPER_VLANS = """\
Routing instance        VLAN name          Tag          Interfaces
default                 default            1            ae0, ae1
default                 mgmt               10           ge-0/0/1
default                 corp               20           ge-0/0/2
"""

JUNIPER_LLDP_DETAIL = """\
------------------------------------------------
Local interface: ge-0/0/1, Parent interface: -
Chassis id: 00:00:5e:00:53:01
Port id: ge-0/0/24
Port description: dist-sw01 ge-0/0/24
System name: dist-sw01
System description: Dist layer switch
------------------------------------------------
Local interface: ge-0/0/2, Parent interface: -
Chassis id: 00:00:5e:00:53:02
Port id: ae0.0
Port description: core-sw01
System name: core-sw01
System description: Core switch
"""

JUNIPER_INT_TERSE = """\
Interface               Admin Link Proto    Local                 Remote
ge-0/0/0                up    up   inet     10.0.3.2/24
ge-0/0/1                up    up   inet     10.0.0.1/30
ge-0/0/2                up    down inet
lo0                     up    up   inet     127.0.0.1/32
"""

FORTINET_CONFIG = """\
config system global
    set hostname "edge-fw01"
end
config system interface
    edit "port1"
        set vdom "root"
        set mode dhcp
        set allowaccess ping
        set defaultgw enable
    next
    edit "vlan10"
        set vdom "root"
        set ip 10.0.10.1 255.255.255.0
        set allowaccess ping
        set type vlan
        set interface "port1"
        set vlanid 10
    next
    edit "vlan20"
        set vdom "root"
        set ip 10.0.20.1 255.255.255.0
        set type vlan
        set interface "port1"
        set vlanid 20
    next
end
"""

FORTINET_STATUS = """\
Version: FortiGate-100F v7.4.1,build2334,230927 (GA)
Firmware Signature: Certified
Virus-DB: 94.00195(2023-10-04 00:48)
Log disk: Need disk check
Hostname: edge-fw01
Private Encryption: Disable
"""

FORTINET_INTERFACES = FORTINET_CONFIG

FORTINET_LLDP = """\
port1:
    total number of neighbors: 1
    neighbor { "core-rtr01" port 1 }
port12:
    total number of neighbors: 0
"""

EXOS_CONFIG = """\
# Module 1 configuration.
configure vlan Default delete ports all
create vlan "server-vlan"
configure vlan "server-vlan" tag 20
create vlan "mgmt"
configure vlan "mgmt" tag 10
configure vlan Default add ports 1
configure vlan server-vlan add ports 2,3,4
"""

EXOS_VERSION = """\
Switch : 800494-00-01, Rev E. 10.0.1.1 - Made on Thu Jan 1 2020
  BootROM: 1.0.1.1
  IMG : ExtremeXOS version 32.1.1.6 v3211b6 by release-manager
  Switch has two slots :
    Slot-1 has X440G2-24t-10G
"""

EXOS_VLANS = """\
Name               VID  Protocol Addr      Flags     Ports
Default            1                        -----     *
mgmt               10                       -----     *:12
server-vlan        20                       -----     2,3,4
"""

EXOS_LLDP = """\
2 : dist-sw02
    Local Port : 2
    Remote Device Name : core-sw01
    Remote Port Id : Gi0/1

3 : dist-sw02
    Local Port : 3
    Remote Device Name : edge-fw01
    Remote Port Id : port1
"""

EXOS_PORTS = """\
1: 1G --UP 10/100/1000BASE-T 10/100/1000BASE-T 1000 full up down 02:2d:00:00:00
2: 1G --UP 10/100/1000BASE-T 10/100/1000BASE-T 1000 full up up 02:2d:00:00:01
3: 1G --DOWN 10/100/1000BASE-T 10/100/1000BASE-T 1000 full up down 02:2d:00:00:02
"""

ARUBA_CONFIG = """\
hostname "dist-sw01"
vlan 10
    name "MGMT"
vlan 20
    name "SRV"
interface 1/1/1
    description "uplink"
interface mgmt
    no shutdown
"""

ARUBA_VERSION = """\
 ArubaOS-CX
 Version	: 10.04.1000
 Build		: 1000
"""

ARUBA_VLANS = """\
VLAN  Name             Status     Reason     Type                 Interfaces
----  -----------      ---------  ---------- -------------------  --------------------
1     DEFAULT_VLAN     Up         ok         Default              No ports
10    MGMT             Up         ok         Static               No ports
20    SRV              Up         ok         Static               1/1/2, 1/1/3
"""

ARUBA_LLDP = """\
LLDP Neighbor Information

Port: 1/1/1
  Chassis-Name: core-sw01

Port: 1/1/2
  Chassis-Name: edge-fw01
"""

ARUBA_INT_BRIEF = """\
Port       Status     Type      Duplex  Speed
1/1/1      up         access     full    10G
1/1/2      up         trunk      full    10G
1/1/3      down       access     full    1G
"""
