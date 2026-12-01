#!/bin/sh
set -eu
if [ "${1:-}" = "snmpd" ]; then
    : "${SNMP_COMMUNITY:?SNMP_COMMUNITY is not set}"
    sed "s/__SNMP_COMMUNITY__/${SNMP_COMMUNITY}/" /etc/snmp/snmpd.conf.tpl > /run/snmpd.conf
    chmod 600 /run/snmpd.conf
fi
exec "$@"
