# snmpd.conf для net-device (імітація мережевого пристрою в мережі lab3-mon)

# Слухати SNMP на UDP/161 усередині контейнера (на хост порт не публікується)
agentAddress udp:161

# Системна група MIB-II (SNMPv2-MIB::system)
sysName     net-device
sysLocation LR3 lab, Docker network lab3-mon (172.29.0.0/24)
sysContact  Oborskyi D.V., IA-34
sysServices 72

# --- Контроль доступу (VACM) ---
# джерело: лише мережа моніторингу; community підставляється з .env
#        sec.name  source           community
com2sec  monNet    172.29.0.0/24    __SNMP_COMMUNITY__
# лише SNMPv2c (v1 і v3 для цієї community не дозволені)
group    monGroup  v2c              monNet
# подання: усе дерево .1 (MIB-II, IF-MIB, HOST-RESOURCES-MIB, UCD-SNMP-MIB)
view     allView   included         .1
# читання - allView, запис - none (SET заборонено), сповіщення - none
access   monGroup  ""  v2c  noauth  exact  allView  none  none
