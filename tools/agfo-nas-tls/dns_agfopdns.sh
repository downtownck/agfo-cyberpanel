#!/usr/bin/env sh
# acme.sh DNS hook for the local PowerDNS (pdnsutil). Touches only the _acme-challenge TXT record.
_agfo_bol(){ _z=$1; while :; do _z=${_z#*.}; case "$_z" in *.*) ;; *) return 1;; esac; pdnsutil list-all-zones 2>/dev/null | grep -qx "$_z" && break; done; _n=${1%."$_z"}; case "$_n" in _acme-challenge*) ;; *) return 1;; esac; }
_agfo_yay(){ pdnsutil increase-serial "$_z" >/dev/null 2>&1; pdnsutil rectify-zone "$_z" >/dev/null 2>&1; pdns_control purge "$_z\$" >/dev/null 2>&1; pdns_control notify "$_z" >/dev/null 2>&1; }
dns_agfopdns_add(){ _agfo_bol "$1" || return 1; pdnsutil add-record "$_z" "$_n" TXT 60 "\"$2\"" >/dev/null 2>&1 || return 1; _agfo_yay; }
dns_agfopdns_rm(){ _agfo_bol "$1" || return 1; pdnsutil delete-rrset "$_z" "$_n" TXT >/dev/null 2>&1; _agfo_yay; return 0; }
